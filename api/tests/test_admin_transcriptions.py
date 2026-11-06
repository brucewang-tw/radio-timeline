"""TK-35：管理端手動重試與改字。T-021、T-022、T-023、T-024。"""

import re
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from api.app.models import AuditLog, Base, Transcription, TranscriptionSegment
from api.tests.factory import channel, recording

AUTH = {"X-Remote-User": "admin"}
TIME_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")


def _audits(s, action, target_id):
    return s.scalars(
        select(AuditLog)
        .where(AuditLog.action == action, AuditLog.target_id == target_id)
        .order_by(AuditLog.id)
    ).all()


def test_T021_retry_failed_resets_and_writes_audit(client, db_session):
    ch = channel(db_session, key="rty")
    _, t = recording(
        db_session, ch, status="failed", text="不要寫進 audit 的全文", last_error="boom",
    )
    t.retry_count = 3
    t.next_retry_at = datetime.now(UTC) + timedelta(minutes=5)
    db_session.flush()

    r = client.post(f"/api/admin/transcriptions/{t.id}/retry", headers=AUTH)
    assert r.status_code == 202
    assert r.json() == {"id": str(t.id), "status": "pending", "retry_count": 0}

    got = db_session.get(Transcription, t.id)
    assert (got.status, got.retry_count, got.next_retry_at, got.last_error) == (
        "pending", 0, None, None,
    )
    assert got.full_text == "不要寫進 audit 的全文"
    rows = _audits(db_session, "transcription.retry", str(t.id))
    assert len(rows) == 1
    assert rows[0].actor == "admin"
    assert rows[0].target_type == "transcription"
    assert rows[0].summary == {
        "before": {"status": "failed", "retry_count": 3},
        "after": {"status": "pending", "retry_count": 0},
    }
    assert "不要寫進 audit" not in str(rows[0].summary)
    assert "full_text" not in rows[0].summary["before"]
    assert "full_text" not in rows[0].summary["after"]


def test_T022_processing_retry_409(client, db_session):
    ch = channel(db_session, key="prc")
    _, t = recording(db_session, ch, status="processing", text="保持不變", last_error="mid")
    t.retry_count = 1
    db_session.flush()
    r = client.post(f"/api/admin/transcriptions/{t.id}/retry", headers=AUTH)
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "CONFLICT"
    got = db_session.get(Transcription, t.id)
    assert got.status == "processing" and got.retry_count == 1 and got.last_error == "mid"
    assert _audits(db_session, "transcription.retry", str(t.id)) == []


def test_retry_completed_pending_and_retry_wait(client, db_session):
    ch = channel(db_session, key="oth")
    _, done = recording(
        db_session, ch, ago=timedelta(hours=3), status="completed", text="已完成的全文",
    )
    done.retry_count = 2
    db_session.flush()
    ok = client.post(f"/api/admin/transcriptions/{done.id}/retry", headers=AUTH)
    assert ok.status_code == 202
    again = db_session.get(Transcription, done.id)
    assert again.status == "pending" and again.retry_count == 0
    assert again.full_text == "已完成的全文"

    _, waiting = recording(db_session, ch, ago=timedelta(hours=2), status="retry_wait", text="等候")
    waiting.retry_count = 2
    waiting.next_retry_at = datetime.now(UTC) + timedelta(minutes=1)
    _, queued = recording(db_session, ch, ago=timedelta(hours=1), status="pending", text="已在佇列")
    queued.retry_count = 1
    db_session.flush()
    for item in (waiting, queued):
        r = client.post(f"/api/admin/transcriptions/{item.id}/retry", headers=AUTH)
        assert r.status_code == 202, item.status
        got = db_session.get(Transcription, item.id)
        assert got.status == "pending" and got.retry_count == 0 and got.next_retry_at is None


def test_T023_edit_segment_rebuilds_full_text_without_history(client, db_session):
    ch = channel(db_session, key="edt")
    rec, t = recording(db_session, ch, status="completed", text="暫", segments=())
    later = TranscriptionSegment(
        transcription_id=t.id, sequence=1, start_ms=1000, end_ms=2000, text="後句",
    )
    earlier = TranscriptionSegment(
        transcription_id=t.id, sequence=0, start_ms=0, end_ms=1000, text="前句",
    )
    db_session.add_all([later, earlier])
    db_session.flush()
    before_ids = {later.id, earlier.id}

    r = client.patch(
        f"/api/admin/segments/{later.id}", headers=AUTH, json={"text": "修正後句子甲乙丙"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body == {
        "id": str(later.id),
        "sequence": 1,
        "start_ms": 1000,
        "end_ms": 2000,
        "text": "修正後句子甲乙丙",
    }
    got = db_session.get(Transcription, t.id)
    assert got.full_text == "前句\n修正後句子甲乙丙"
    assert got.edited_at is not None
    segs = db_session.scalars(
        select(TranscriptionSegment).where(TranscriptionSegment.transcription_id == t.id)
    ).all()
    assert {s.id for s in segs} == before_ids
    assert len(segs) == 2

    public = client.get(f"/api/recordings/{rec.id}/transcription")
    assert public.status_code == 200
    pub = public.json()
    assert pub["full_text"] == "前句\n修正後句子甲乙丙"
    assert pub["edited_at"] is not None and TIME_RE.fullmatch(pub["edited_at"])
    assert [s["text"] for s in pub["segments"]] == ["前句", "修正後句子甲乙丙"]

    rows = _audits(db_session, "transcription.edit", str(t.id))
    assert len(rows) == 1
    assert rows[0].summary == {"transcription_id": str(t.id), "segment_id": str(later.id)}
    assert "修正後句子甲乙丙" not in str(rows[0].summary)
    assert "前句" not in str(rows[0].summary)
    assert "transcription_revisions" not in Base.metadata.tables
    assert "segment_history" not in Base.metadata.tables


def test_T024_empty_segment_text_400(client, db_session):
    ch = channel(db_session, key="emp")
    _, t = recording(
        db_session, ch, status="completed", text="原句", segments=((0, 500, "原句"),),
    )
    seg = db_session.scalars(
        select(TranscriptionSegment).where(TranscriptionSegment.transcription_id == t.id)
    ).one()
    for text in ("", "   ", "\n"):
        r = client.patch(f"/api/admin/segments/{seg.id}", headers=AUTH, json={"text": text})
        assert r.status_code == 400, repr(text)
        assert r.json()["error"]["code"] == "VALIDATION_ERROR"
        assert r.json()["error"]["details"]["field"] == "text"
    got = db_session.get(TranscriptionSegment, seg.id)
    assert got.text == "原句"
    assert db_session.get(Transcription, t.id).full_text == "原句"
    assert db_session.get(Transcription, t.id).edited_at is None
    assert _audits(db_session, "transcription.edit", str(t.id)) == []


def test_segment_timestamps_not_editable(client, db_session):
    ch = channel(db_session, key="tms")
    _, t = recording(
        db_session, ch, status="completed", text="句", segments=((0, 800, "句"),),
    )
    seg = db_session.scalars(
        select(TranscriptionSegment).where(TranscriptionSegment.transcription_id == t.id)
    ).one()
    r = client.patch(
        f"/api/admin/segments/{seg.id}", headers=AUTH,
        json={"text": "新句", "start_ms": 9, "end_ms": 99, "sequence": 3},
    )
    assert r.status_code == 400
    assert r.json()["error"]["details"]["field"] == "start_ms"
    got = db_session.get(TranscriptionSegment, seg.id)
    assert (got.text, got.start_ms, got.end_ms, got.sequence) == ("句", 0, 800, 0)


def test_patch_full_text_only_without_segments(client, db_session):
    ch = channel(db_session, key="ful")
    _, t = recording(db_session, ch, status="completed", text="舊全文", segments=())
    r = client.patch(
        f"/api/admin/transcriptions/{t.id}", headers=AUTH, json={"full_text": "只有全文沒有句子"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["full_text"] == "只有全文沒有句子"
    assert body["id"] == str(t.id)
    assert TIME_RE.fullmatch(body["edited_at"])
    rows = _audits(db_session, "transcription.edit", str(t.id))
    assert len(rows) == 1
    assert rows[0].summary == {"transcription_id": str(t.id)}
    assert "只有全文沒有句子" not in str(rows[0].summary)

    blank = client.patch(
        f"/api/admin/transcriptions/{t.id}", headers=AUTH, json={"full_text": ""},
    )
    assert blank.status_code == 200 and blank.json()["full_text"] == ""

    db_session.add(TranscriptionSegment(
        transcription_id=t.id, sequence=0, start_ms=0, end_ms=10, text="已有句",
    ))
    db_session.flush()
    blocked = client.patch(
        f"/api/admin/transcriptions/{t.id}", headers=AUTH, json={"full_text": "不該寫入"},
    )
    assert blocked.status_code == 409
    assert blocked.json()["error"]["code"] == "CONFLICT"
    assert "segment" in blocked.json()["error"]["message"]
    assert db_session.get(Transcription, t.id).full_text == ""
    assert len(_audits(db_session, "transcription.edit", str(t.id))) == 2


def test_missing_and_unauthenticated(client):
    missing = client.post(f"/api/admin/transcriptions/{uuid.uuid4()}/retry")
    assert missing.status_code == 401
    assert missing.json()["error"] == {"code": "UNAUTHORIZED", "message": "未驗證", "details": {}}
    blank = client.patch(
        f"/api/admin/segments/{uuid.uuid4()}",
        headers={"X-Remote-User": " "},
        json={"text": "x"},
    )
    assert blank.status_code == 401 and blank.json()["error"]["message"] == "未驗證"
    no_actor = client.patch(
        f"/api/admin/transcriptions/{uuid.uuid4()}", json={"full_text": "x"},
    )
    assert no_actor.status_code == 401

    bad = client.post("/api/admin/transcriptions/not-a-uuid/retry", headers=AUTH)
    assert bad.status_code == 404 and bad.json()["error"]["code"] == "NOT_FOUND"
    absent = client.patch(
        f"/api/admin/segments/{uuid.uuid4()}", headers=AUTH, json={"text": "有字"},
    )
    assert absent.status_code == 404
