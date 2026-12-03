"""TK-36：保留天數設定。T-027、T-044。"""

import re

from sqlalchemy import select

from api.app.models import AuditLog, Setting

AUTH = {"X-Remote-User": "admin"}
TIME_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
KEY = "audio_retention_days"


def _audits(s):
    return s.scalars(
        select(AuditLog)
        .where(AuditLog.action == "settings.retention.update", AuditLog.target_id == KEY)
        .order_by(AuditLog.id)
    ).all()


def test_T044_default_retention_is_14(client, db_session):
    row = db_session.get(Setting, KEY)
    assert row is not None and row.value == 14
    r = client.get("/api/admin/settings/retention", headers=AUTH)
    assert r.status_code == 200
    body = r.json()
    assert body["retention_days"] == 14
    assert body["min"] == 1 and body["max"] == 365
    assert body["updated_by"] == "system"
    assert TIME_RE.fullmatch(body["updated_at"])
    assert _audits(db_session) == []


def test_put_bounds_and_audit(client, db_session):
    first = client.put(
        "/api/admin/settings/retention", headers=AUTH, json={"retention_days": 1},
    )
    assert first.status_code == 200
    assert first.json()["retention_days"] == 1
    assert first.json()["min"] == 1 and first.json()["max"] == 365
    assert first.json()["updated_by"] == "admin"
    assert TIME_RE.fullmatch(first.json()["updated_at"])
    assert db_session.get(Setting, KEY).value == 1

    second = client.put(
        "/api/admin/settings/retention",
        headers={"X-Remote-User": "ops"},
        json={"retention_days": 365},
    )
    assert second.status_code == 200
    body = second.json()
    assert body["retention_days"] == 365 and body["updated_by"] == "ops"
    got = client.get("/api/admin/settings/retention", headers=AUTH)
    assert got.json()["retention_days"] == 365
    assert got.json()["updated_by"] == "ops"

    rows = _audits(db_session)
    assert [row.summary for row in rows] == [{"from": 14, "to": 1}, {"from": 1, "to": 365}]
    assert all(row.actor in {"admin", "ops"} for row in rows)
    assert all(row.target_type == "settings" and row.target_id == KEY for row in rows)
    assert rows[0].actor == "admin" and rows[1].actor == "ops"


def test_T027_invalid_retention_400(client, db_session):
    for body in (
        {"retention_days": 0},
        {"retention_days": 366},
        {"retention_days": -1},
        {"retention_days": "a"},
        {"retention_days": "45"},
        {"retention_days": 14.5},
        {"retention_days": True},
        {},
    ):
        r = client.put("/api/admin/settings/retention", headers=AUTH, json=body)
        assert r.status_code == 400, body
        err = r.json()["error"]
        assert err["code"] == "VALIDATION_ERROR"
        assert err["message"] == "retention_days 必須介於 1 到 365"
        assert err["details"]["field"] == "retention_days"
    assert db_session.get(Setting, KEY).value == 14
    assert _audits(db_session) == []


def test_get_missing_row_does_not_insert(client, db_session):
    db_session.delete(db_session.get(Setting, KEY))
    db_session.flush()
    r = client.get("/api/admin/settings/retention", headers=AUTH)
    assert r.status_code == 200
    body = r.json()
    assert body["retention_days"] == 14
    assert body["min"] == 1 and body["max"] == 365
    assert body["updated_at"] is None and body["updated_by"] is None
    assert set(body["capacity_estimate"]) >= {
        "sample_sufficient", "daily_mb", "estimated_total_mb", "disk_total_bytes",
        "disk_used_bytes", "projected_disk_used_pct", "over_threshold",
    }
    assert db_session.get(Setting, KEY) is None
    assert _audits(db_session) == []

    created = client.put(
        "/api/admin/settings/retention", headers=AUTH, json={"retention_days": 30},
    )
    assert created.status_code == 200
    assert created.json()["retention_days"] == 30
    assert db_session.get(Setting, KEY).value == 30
    assert _audits(db_session)[0].summary == {"from": 14, "to": 30}


def test_unauthenticated_401(client):
    missing = client.get("/api/admin/settings/retention")
    assert missing.status_code == 401
    assert missing.json()["error"] == {"code": "UNAUTHORIZED", "message": "未驗證", "details": {}}
    blank = client.put(
        "/api/admin/settings/retention",
        headers={"X-Remote-User": " "},
        json={"retention_days": 14},
    )
    assert blank.status_code == 401
    assert blank.json()["error"]["message"] == "未驗證"
