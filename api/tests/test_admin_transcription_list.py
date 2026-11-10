"""只讀 GET /api/admin/transcriptions：篩選、分頁、401、時間格式。不寫 audit。"""

import re
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select

from api.app.models import AuditLog, Transcription
from api.tests.factory import channel, recording

AUTH = {"X-Remote-User": "admin"}
TIME_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")


def _set(tx: Transcription, status: str, *, error: str | None, retry: int, when: datetime):
    tx.status = status
    tx.last_error = error
    tx.retry_count = retry
    tx.updated_at = when
    tx.edited_at = when if status == "completed" else None


def test_list_filters_orders_and_iso(client, db_session):
    ch = channel(db_session, key="txl")
    other = channel(db_session, key="txo")
    base = datetime(2026, 11, 4, 1, 0, tzinfo=UTC)
    rows = []
    for ago, status, error, retry in (
        (timedelta(hours=5), "failed", "引擎失敗", 3),
        (timedelta(hours=3), "pending", None, 0),
        (timedelta(hours=1), "completed", None, 1),
        (timedelta(hours=4), "retry_wait", "還在等", 1),
    ):
        rec, tx = recording(
            db_session, ch, ago=ago, status=status, text="不要出現在列表", last_error=error,
        )
        rec.started_at = base + (timedelta(hours=5) - ago)
        rec.ended_at = rec.started_at + timedelta(seconds=8)
        stamp = datetime(2026, 11, 4, 8, 0, 1, 654321, tzinfo=UTC)
        _set(tx, status, error=error, retry=retry, when=stamp)
        rows.append((rec, tx))
    rec_o, tx_o = recording(
        db_session, other, ago=timedelta(hours=2), status="failed", last_error="別台",
    )
    rec_o.started_at = base + timedelta(hours=6)
    _set(tx_o, "failed", error="別台", retry=2, when=datetime(2026, 11, 4, 9, 0, tzinfo=UTC))
    db_session.flush()
    audits_before = db_session.scalar(select(func.count()).select_from(AuditLog))

    listed = client.get(
        "/api/admin/transcriptions",
        headers=AUTH,
        params={"channel_id": str(ch.id), "page_size": 2},
    )
    assert listed.status_code == 200
    body = listed.json()
    assert body["page"] == 1 and body["page_size"] == 2 and body["total"] == 4
    # newest started_at first: completed (base+4h), pending (base+2h)
    assert [i["status"] for i in body["items"]] == ["completed", "pending"]
    first = body["items"][0]
    assert set(first) == {
        "id", "status", "retry_count", "last_error", "updated_at", "edited_at", "recording",
    }
    assert first["id"] == str(rows[2][1].id)
    assert first["retry_count"] == 1 and first["last_error"] is None
    assert first["updated_at"] == "2026-11-04T08:00:01Z"
    assert first["edited_at"] == "2026-11-04T08:00:01Z"
    assert TIME_RE.fullmatch(first["updated_at"])
    assert TIME_RE.fullmatch(first["recording"]["started_at"])
    rec_body = first["recording"]
    assert rec_body["channel_key"] == "txl" and rec_body["channel_name"] == "頻道txl"
    assert rec_body["duration_ms"] == 8000
    assert "不要出現在列表" not in listed.text
    assert "full_text" not in first

    page2 = client.get(
        "/api/admin/transcriptions",
        headers=AUTH,
        params={"channel_id": str(ch.id), "page": 2, "page_size": 2},
    )
    assert [i["status"] for i in page2.json()["items"]] == ["retry_wait", "failed"]
    assert page2.json()["total"] == 4

    only_failed = client.get(
        "/api/admin/transcriptions",
        headers=AUTH,
        params={"status": "failed", "channel_id": str(ch.id)},
    )
    assert only_failed.status_code == 200
    assert only_failed.json()["total"] == 1
    assert only_failed.json()["items"][0]["last_error"] == "引擎失敗"
    assert only_failed.json()["items"][0]["retry_count"] == 3

    window = client.get(
        "/api/admin/transcriptions",
        headers=AUTH,
        params={
            "channel_id": str(ch.id),
            "from": "2026-11-04T03:00:00Z",
            "to": "2026-11-04T05:00:00Z",
        },
    )
    # base is 01:00; pending at 03:00, completed at 05:00 inclusive
    assert [i["status"] for i in window.json()["items"]] == ["completed", "pending"]

    other_only = client.get(
        "/api/admin/transcriptions",
        headers=AUTH,
        params={"channel_id": str(other.id), "status": "failed"},
    )
    assert [i["id"] for i in other_only.json()["items"]] == [str(tx_o.id)]
    assert db_session.scalar(select(func.count()).select_from(AuditLog)) == audits_before
    db_session.refresh(rows[0][1])
    assert rows[0][1].status == "failed" and rows[0][1].retry_count == 3

    defaults = client.get(
        "/api/admin/transcriptions", headers=AUTH, params={"channel_id": str(ch.id)},
    )
    assert defaults.json()["page"] == 1 and defaults.json()["page_size"] == 50
    assert defaults.json()["total"] == 4


def test_invalid_status_and_page_400(client, db_session):
    ch = channel(db_session, key="txb")
    _, tx = recording(db_session, ch, status="retry_wait", last_error="等")
    db_session.flush()
    bad_status = client.get(
        "/api/admin/transcriptions", headers=AUTH, params={"status": "retry_wait"},
    )
    assert bad_status.status_code == 400
    assert bad_status.json()["error"]["code"] == "VALIDATION_ERROR"
    assert bad_status.json()["error"]["details"]["field"] == "status"
    still = client.get(
        "/api/admin/transcriptions", headers=AUTH, params={"channel_id": str(ch.id)},
    )
    assert still.json()["total"] == 1 and still.json()["items"][0]["status"] == "retry_wait"
    assert still.json()["items"][0]["id"] == str(tx.id)

    naive = client.get(
        "/api/admin/transcriptions", headers=AUTH, params={"from": "2026-11-04T05:00:00"},
    )
    assert naive.status_code == 400
    assert "時區" in naive.json()["error"]["message"]
    assert naive.json()["error"]["details"]["field"] == "from"
    for params in ({"page_size": 201}, {"page_size": 0}, {"page_size": "abc"}, {"page": 0},
                   {"channel_id": "not-a-uuid"}, {"from": "yesterday"},
                   {"from": "2026-11-04T05:00:00Z", "to": "2026-11-04T04:00:00Z"}):
        r = client.get("/api/admin/transcriptions", headers=AUTH, params=params)
        assert r.status_code == 400, params
        assert r.json()["error"]["code"] == "VALIDATION_ERROR"


def test_list_requires_actor(client):
    missing = client.get("/api/admin/transcriptions")
    assert missing.status_code == 401
    assert missing.json()["error"]["message"] == "未驗證"
    blank = client.get("/api/admin/transcriptions", headers={"X-Remote-User": " "})
    assert blank.status_code == 401
