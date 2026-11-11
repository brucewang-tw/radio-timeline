"""TK-34：管理端頻道 CRUD。T-025、T-026、T-041（掃描自動建立，停用後不收檔）。"""

import os
import re
import time

from sqlalchemy import select

from api.app.models import AuditLog, Channel
from api.tests.factory import channel as make_channel
from api.tests.factory import recording
from worker.importer.scanner import (
    CHANNEL_INACTIVE,
    db_channel_lookup,
    db_known_source,
    scan,
)

AUTH = {"X-Remote-User": "admin"}
TIME_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
FIELDS = {
    "id", "channel_key", "name", "frequency_mhz", "description", "sort_order",
    "is_active", "created_at", "updated_at",
}


def _audits(s, action, target_id):
    return s.scalars(
        select(AuditLog)
        .where(AuditLog.action == action, AuditLog.target_id == target_id)
        .order_by(AuditLog.id)
    ).all()


def test_crud_writes_audit_and_duplicate_key_409(client, db_session):  # T-025
    created = client.post("/api/admin/channels", headers=AUTH, json={
        "channel_key": "TWR",
        "name": " 塔台 ",
        "frequency_mhz": 118.1,
        "description": "示範",
        "sort_order": 2,
        "is_active": True,
    })
    assert created.status_code == 201
    body = created.json()
    assert set(body) == FIELDS
    assert body["channel_key"] == "twr"
    assert body["name"] == "塔台"
    assert body["frequency_mhz"] == 118.1
    assert body["description"] == "示範"
    assert body["sort_order"] == 2 and body["is_active"] is True
    assert TIME_RE.fullmatch(body["created_at"])
    assert TIME_RE.fullmatch(body["updated_at"])
    cid = body["id"]

    again = client.post("/api/admin/channels", headers=AUTH, json={
        "channel_key": "twr", "name": "另一個",
    })
    assert again.status_code == 409
    assert again.json()["error"]["code"] == "CONFLICT"
    assert again.json()["error"]["details"]["field"] == "channel_key"
    assert len(_audits(db_session, "channel.create", cid)) == 1

    got = client.get(f"/api/admin/channels/{cid}", headers=AUTH)
    assert got.status_code == 200 and got.json()["name"] == "塔台"
    missing = client.get("/api/admin/channels/not-a-uuid", headers=AUTH)
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "NOT_FOUND"

    other = client.post("/api/admin/channels", headers=AUTH, json={
        "channel_key": "ops", "name": "備用",
    })
    assert other.status_code == 201
    other_id = other.json()["id"]
    assert other.json()["frequency_mhz"] is None
    assert other.json()["description"] is None
    assert other.json()["sort_order"] == 0 and other.json()["is_active"] is True

    clash = client.patch(f"/api/admin/channels/{other_id}", headers=AUTH, json={
        "channel_key": "TWR",
    })
    assert clash.status_code == 409
    assert clash.json()["error"]["code"] == "CONFLICT"
    assert db_session.get(Channel, other_id).channel_key == "ops"

    patched = client.patch(f"/api/admin/channels/{cid}", headers=AUTH, json={
        "name": "塔臺", "is_active": False,
    })
    assert patched.status_code == 200
    assert patched.json()["name"] == "塔臺"
    assert patched.json()["is_active"] is False
    assert patched.json()["channel_key"] == "twr"
    updates = _audits(db_session, "channel.update", cid)
    assert len(updates) == 1
    assert updates[0].actor == "admin"
    assert updates[0].target_type == "channel"
    assert updates[0].summary == {
        "before": {"name": "塔台", "is_active": True},
        "after": {"name": "塔臺", "is_active": False},
    }
    assert "full_text" not in updates[0].summary
    assert "diff" not in updates[0].summary

    listed = client.get("/api/admin/channels", headers=AUTH)
    assert listed.status_code == 200
    keys = [i["channel_key"] for i in listed.json()["items"]]
    assert "twr" in keys and "ops" in keys
    ours = [k for k in keys if k in {"ops", "twr"}]
    assert ours == ["ops", "twr"]  # sort_order 0 在 2 前面，含停用的 twr
    public = client.get("/api/channels")
    assert "twr" not in [i["channel_key"] for i in public.json()["items"]]
    assert "ops" in [i["channel_key"] for i in public.json()["items"]]

    logs = client.get("/api/admin/audit-logs", headers=AUTH, params={"action": "channel.create"})
    assert logs.status_code == 200
    mine = [i for i in logs.json()["items"] if i["target_id"] == cid]
    assert len(mine) == 1
    assert mine[0]["summary"]["before"] is None
    assert mine[0]["summary"]["after"]["channel_key"] == "twr"
    assert mine[0]["summary"]["after"]["frequency_mhz"] == 118.1
    assert mine[0]["actor"] == "admin"
    assert TIME_RE.fullmatch(mine[0]["occurred_at"])

    removed = client.delete(f"/api/admin/channels/{other_id}", headers=AUTH)
    assert removed.status_code == 204
    assert removed.content == b""
    assert client.get(f"/api/admin/channels/{other_id}", headers=AUTH).status_code == 404
    deleted = _audits(db_session, "channel.delete", other_id)
    assert len(deleted) == 1
    assert deleted[0].summary["before"]["channel_key"] == "ops"
    assert deleted[0].summary["after"] is None
    assert db_session.get(Channel, other_id) is None


def test_delete_channel_with_recordings_409(client, db_session):  # T-026
    ch = make_channel(db_session, key="hasrec")
    recording(db_session, ch)
    r = client.delete(f"/api/admin/channels/{ch.id}", headers=AUTH)
    assert r.status_code == 409
    err = r.json()["error"]
    assert err["code"] == "CONFLICT"
    assert "停用" in err["message"]
    assert db_session.get(Channel, ch.id) is not None
    assert _audits(db_session, "channel.delete", str(ch.id)) == []


def test_unauthenticated_401(client):
    missing = client.get("/api/admin/channels")
    assert missing.status_code == 401
    assert missing.json()["error"] == {"code": "UNAUTHORIZED", "message": "未驗證", "details": {}}
    blank = client.post("/api/admin/channels", headers={"X-Remote-User": "  "}, json={
        "channel_key": "x", "name": "x",
    })
    assert blank.status_code == 401
    assert blank.json()["error"]["message"] == "未驗證"


def test_validation_400(client):
    bad = [
        {"name": "只有名稱"},
        {"channel_key": "tw-r", "name": "塔台"},
        {"channel_key": "a" * 33, "name": "太長"},
        {"channel_key": "ok", "name": ""},
        {"channel_key": "ok", "name": "n" * 101},
        {"channel_key": "ok", "name": "好", "sort_order": 1.5},
        {"channel_key": "ok", "name": "好", "is_active": "true"},
        {"channel_key": "ok", "name": "好", "frequency_mhz": "118.1"},
        {"channel_key": "ok", "name": "好", "extra": 1},
    ]
    for body in bad:
        r = client.post("/api/admin/channels", headers=AUTH, json=body)
        assert r.status_code == 400, body
        assert r.json()["error"]["code"] == "VALIDATION_ERROR"


def test_T041_scan_imports_without_admin_create(client, db_session, tmp_path):
    """尚未建檔的代號由掃描建立；不必先在後台新增。停用後不匯入、不重新啟用。"""
    path = tmp_path / "2026/11/04/newch_20261104_093015.mp3"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"ID3data")
    now = time.time()
    os.utime(path, (now - 600, now - 600))

    def run():
        return scan(
            [tmp_path],
            known_source=db_known_source(db_session),
            channel_lookup=db_channel_lookup(db_session),
            now=now,
        )

    first = run()
    assert [c.channel_key for c in first.candidates] == ["newch"]
    assert first.errors == []
    ch = db_session.scalar(select(Channel).where(Channel.channel_key == "newch"))
    assert ch.is_active is True and ch.name == "newch"
    cid = str(ch.id)

    duplicate = client.post("/api/admin/channels", headers=AUTH, json={
        "channel_key": "NEWCH", "name": "新頻道", "is_active": True,
    })
    assert duplicate.status_code == 409

    off = client.patch(f"/api/admin/channels/{cid}", headers=AUTH, json={"is_active": False})
    assert off.status_code == 200
    third = run()
    assert third.candidates == []
    assert [e.reason for e in third.errors] == [CHANNEL_INACTIVE]
    db_session.refresh(ch)
    assert ch.is_active is False and ch.name == "newch"

    on = client.patch(f"/api/admin/channels/{cid}", headers=AUTH, json={"is_active": True})
    assert on.status_code == 200
    assert [c.channel_key for c in run().candidates] == ["newch"]
