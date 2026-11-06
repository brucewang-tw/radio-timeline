"""TK-33／T-031：audit 寫入只存前後值；GET /api/admin/audit-logs 篩選、分頁、401、時間格式。"""

import re
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import delete, select

from api.app.audit import write_audit
from api.app.models import AuditLog

AUTH = {"X-Remote-User": "admin"}
TIME_RE = r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$"


def _clear(s):
    s.execute(delete(AuditLog))
    s.flush()


def test_write_audit_persists_before_after_only(db_session):
    _clear(db_session)
    transcript = "塔臺你好，這裡是緊急頻道。" * 40
    row = write_audit(
        db_session,
        actor="admin",
        action="settings.retention.update",
        target_type="settings",
        target_id="audio_retention_days",
        summary={"from": 14, "to": 45},
        source_ip="10.0.0.5",
        occurred_at=datetime(2026, 11, 4, 9, 0, 1, 654321, tzinfo=UTC),
    )
    db_session.expire_all()
    got = db_session.scalar(select(AuditLog).where(AuditLog.id == row.id))
    assert got.summary == {"from": 14, "to": 45}
    assert transcript not in str(got.summary)
    assert "diff" not in got.summary
    assert set(got.summary) <= {"from", "to", "before", "after"}
    assert got.actor == "admin"
    assert got.action == "settings.retention.update"
    assert got.target_type == "settings"
    assert got.target_id == "audio_retention_days"
    assert str(got.source_ip).split("/", 1)[0] == "10.0.0.5"
    assert got.occurred_at == datetime(2026, 11, 4, 9, 0, 1, 654321, tzinfo=UTC)

    empty = write_audit(
        db_session,
        actor="system",
        action="recording.audio_purged",
        target_type="recording",
    )
    db_session.expire_all()
    stored = db_session.get(AuditLog, empty.id)
    assert stored.summary == {}
    assert stored.source_ip is None

    with pytest.raises(ValueError, match="full-text diff"):
        write_audit(
            db_session,
            actor="admin",
            action="transcription.edit",
            target_type="transcription",
            target_id="abc",
            summary={"diff": "--- a\n+++ b", "full_text": transcript},
        )


def test_list_filters_by_action_and_paginates(client, db_session):
    _clear(db_session)
    base = datetime(2026, 11, 4, 9, 0, tzinfo=UTC)
    # 同秒兩筆，較新的 id 要排前面；其餘依 occurred_at 新到舊。
    same = base + timedelta(minutes=3)
    specs = [
        ("channel.create", base, {"before": None, "after": {"channel_key": "twr"}}),
        ("settings.retention.update", base + timedelta(minutes=1), {"from": 14, "to": 30}),
        ("channel.update", same, {"before": "舊", "after": "新"}),
        ("settings.retention.update", same, {"from": 30, "to": 45}),
        (
            "transcription.retry",
            base + timedelta(minutes=5, microseconds=987654),
            {"from": "failed", "to": "pending"},
        ),
    ]
    rows = [
        write_audit(
            db_session,
            actor="admin",
            action=action,
            target_type="settings" if action.startswith("settings") else "channel",
            target_id="audio_retention_days" if action.startswith("settings") else f"ch-{i}",
            summary=summary,
            source_ip="10.0.0.5" if action == "settings.retention.update" else None,
            occurred_at=when,
        )
        for i, (action, when, summary) in enumerate(specs)
    ]
    newer_same, older_same = rows[3], rows[2]
    assert newer_same.id > older_same.id

    page1 = client.get("/api/admin/audit-logs", headers=AUTH, params={"page_size": 2})
    assert page1.status_code == 200
    body = page1.json()
    assert body["page"] == 1 and body["page_size"] == 2 and body["total"] == 5
    assert [i["id"] for i in body["items"]] == [rows[4].id, newer_same.id]
    assert [i["action"] for i in body["items"]] == [
        "transcription.retry",
        "settings.retention.update",
    ]

    page2 = client.get("/api/admin/audit-logs", headers=AUTH, params={"page": 2, "page_size": 2})
    assert page2.status_code == 200
    body2 = page2.json()
    assert body2["page"] == 2 and body2["page_size"] == 2 and body2["total"] == 5
    assert [i["id"] for i in body2["items"]] == [older_same.id, rows[1].id]

    page3 = client.get("/api/admin/audit-logs", headers=AUTH, params={"page": 3, "page_size": 2})
    assert [i["id"] for i in page3.json()["items"]] == [rows[0].id]
    assert page3.json()["total"] == 5

    beyond = client.get("/api/admin/audit-logs", headers=AUTH, params={"page": 4, "page_size": 2})
    assert beyond.json()["items"] == [] and beyond.json()["total"] == 5

    filtered = client.get(
        "/api/admin/audit-logs",
        headers=AUTH,
        params={"action": "settings.retention.update", "page_size": 50},
    )
    assert filtered.status_code == 200
    found = filtered.json()
    assert found["total"] == 2
    assert found["page"] == 1 and found["page_size"] == 50
    assert [i["action"] for i in found["items"]] == [
        "settings.retention.update",
        "settings.retention.update",
    ]
    assert [i["summary"] for i in found["items"]] == [
        {"from": 30, "to": 45},
        {"from": 14, "to": 30},
    ]
    assert found["items"][0]["source_ip"] == "10.0.0.5"
    assert found["items"][0]["target_type"] == "settings"
    assert found["items"][0]["target_id"] == "audio_retention_days"
    assert found["items"][0]["actor"] == "admin"
    other = {"channel.create", "channel.update", "transcription.retry"}
    assert not other & {i["action"] for i in found["items"]}


def test_list_filters_by_time_range(client, db_session):
    _clear(db_session)
    base = datetime(2026, 11, 4, 9, 0, tzinfo=UTC)
    rows = [
        write_audit(
            db_session,
            actor="admin",
            action="channel.create",
            target_type="channel",
            target_id=str(i),
            summary={"before": None, "after": i},
            occurred_at=base + timedelta(minutes=i),
        )
        for i in range(3)
    ]
    r = client.get(
        "/api/admin/audit-logs",
        headers=AUTH,
        params={"from": "2026-11-04T09:01:00Z", "to": "2026-11-04T09:02:00Z"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["total"] == 2
    assert [i["id"] for i in body["items"]] == [rows[2].id, rows[1].id]

    only_from = client.get(
        "/api/admin/audit-logs",
        headers=AUTH,
        params={"from": "2026-11-04T09:02:00+00:00"},
    )
    assert [i["id"] for i in only_from.json()["items"]] == [rows[2].id]


def test_occurred_at_has_no_milliseconds(client, db_session):
    _clear(db_session)
    write_audit(
        db_session,
        actor="admin",
        action="import.manual_trigger",
        target_type="import_job",
        summary={"before": "idle", "after": "running"},
        occurred_at=datetime(2026, 11, 4, 1, 30, 15, 999999, tzinfo=UTC),
    )
    r = client.get("/api/admin/audit-logs", headers=AUTH)
    assert r.status_code == 200
    item = r.json()["items"][0]
    assert item["occurred_at"] == "2026-11-04T01:30:15Z"
    assert re.fullmatch(TIME_RE, item["occurred_at"])


def test_page_size_over_200_rejected(client):
    for params in ({"page_size": 201}, {"page_size": 0}, {"page_size": -1}, {"page_size": "abc"}):
        r = client.get("/api/admin/audit-logs", headers=AUTH, params=params)
        assert r.status_code == 400, params
        assert r.json()["error"]["code"] == "VALIDATION_ERROR"
        assert r.json()["error"]["details"]["field"] == "page_size"

    ok = client.get("/api/admin/audit-logs", headers=AUTH, params={"page_size": 200})
    assert ok.status_code == 200
    assert ok.json()["page_size"] == 200


def test_unknown_action_and_bad_time_400(client):
    bad_action = client.get("/api/admin/audit-logs", headers=AUTH, params={"action": "nope"})
    assert bad_action.status_code == 400
    assert bad_action.json()["error"]["code"] == "VALIDATION_ERROR"
    assert bad_action.json()["error"]["details"]["field"] == "action"

    for params in (
        {"from": "yesterday"},
        {"to": "2026-11-04T00:00:00"},
        {"from": "2026-11-04T05:00:00Z", "to": "2026-11-04T04:00:00Z"},
        {"page": 0},
    ):
        r = client.get("/api/admin/audit-logs", headers=AUTH, params=params)
        assert r.status_code == 400, params
        assert r.json()["error"]["code"] == "VALIDATION_ERROR"


def test_unauthenticated_401(client):
    missing = client.get("/api/admin/audit-logs")
    assert missing.status_code == 401
    assert missing.json()["error"] == {"code": "UNAUTHORIZED", "message": "未驗證", "details": {}}

    for value in ("", "   ", "\t"):
        blank = client.get("/api/admin/audit-logs", headers={"X-Remote-User": value})
        assert blank.status_code == 401, repr(value)
        assert blank.json()["error"]["message"] == "未驗證"
        assert blank.json()["error"]["code"] == "UNAUTHORIZED"


def test_default_page_is_50(client, db_session):
    _clear(db_session)
    r = client.get("/api/admin/audit-logs", headers=AUTH)
    assert r.status_code == 200
    body = r.json()
    assert body == {"items": [], "page": 1, "page_size": 50, "total": 0}
