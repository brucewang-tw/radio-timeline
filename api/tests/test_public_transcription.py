"""TK-17 合約測試：GET /api/recordings/{id}/transcription（Spec 7.1）。"""
import uuid
from datetime import timedelta

from api.tests.factory import channel, recording

SEGS = [(1380, 2700, "這裡是緊急頻道。"), (0, 820, "塔臺你好，"), (3460, 5460, "請確認。")]


def test_completed_200_structure(client, db_session):
    ch = channel(db_session)
    r, t = recording(db_session, ch, status="completed", text="a\nb\nc", segments=SEGS)
    res = client.get(f"/api/recordings/{r.id}/transcription")
    assert res.status_code == 200
    b = res.json()
    assert set(b) == {"recording_id", "status", "full_text", "edited_at", "segments"}
    assert b["recording_id"] == str(r.id) and b["status"] == "completed"
    assert b["full_text"] == "a\nb\nc" and b["edited_at"] is None
    assert [g["sequence"] for g in b["segments"]] == [0, 1, 2]  # 依 sequence 排序
    assert [g["text"] for g in b["segments"]] == [x[2] for x in SEGS]
    for g in b["segments"]:
        assert set(g) == {"id", "sequence", "start_ms", "end_ms", "text"}
        uuid.UUID(g["id"])
    assert "last_error" not in res.text and "source_path" not in res.text


def test_segments_ordered_by_sequence_not_insert(client, db_session):
    from api.app.models import TranscriptionSegment
    ch = channel(db_session)
    r, t = recording(db_session, ch, status="completed", text="x")
    for seq in (2, 0, 1):  # 亂序寫入
        db_session.add(TranscriptionSegment(transcription_id=t.id, sequence=seq,
                                            start_ms=seq * 1000, end_ms=seq * 1000 + 500,
                                            text=str(seq)))
    db_session.flush()
    b = client.get(f"/api/recordings/{r.id}/transcription").json()
    assert [g["text"] for g in b["segments"]] == ["0", "1", "2"]


def test_empty_completed_200(client, db_session):
    ch = channel(db_session)
    r, _ = recording(db_session, ch, status="completed", text="")
    b = client.get(f"/api/recordings/{r.id}/transcription").json()
    assert b["full_text"] == "" and b["segments"] == []


def test_not_completed_404(client, db_session):
    ch = channel(db_session)
    for n, st in enumerate(("pending", "processing", "retry_wait", "failed")):
        r, _ = recording(db_session, ch, ago=timedelta(minutes=n + 1), status=st,
                         text="不可外洩", segments=[(0, 100, "不可外洩")],
                         last_error="boom")
        res = client.get(f"/api/recordings/{r.id}/transcription")
        assert res.status_code == 404, st
        assert res.json()["error"]["code"] == "NOT_FOUND"
        assert "不可外洩" not in res.text and "boom" not in res.text


def test_missing_and_bad_id_404(client):
    assert client.get(f"/api/recordings/{uuid.uuid4()}/transcription").status_code == 404
    assert client.get("/api/recordings/not-a-uuid/transcription").status_code == 404


def test_no_patch_endpoint(client, db_session):
    ch = channel(db_session)
    r, _ = recording(db_session, ch, status="completed", text="x")
    assert client.patch(f"/api/recordings/{r.id}/transcription", json={}).status_code == 405
