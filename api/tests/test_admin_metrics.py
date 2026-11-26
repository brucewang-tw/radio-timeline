"""T-078：轉錄吞吐量。rtf 為 null 時 keeping_up 也是 null。"""

from datetime import UTC, datetime, timedelta

from sqlalchemy import delete

from api.app.metrics import transcription_metrics
from api.app.models import Recording, Transcription, TranscriptionSegment
from api.tests.factory import channel, recording

FIXED = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)
HEADERS = {"X-Remote-User": "wang"}


def _wipe(session) -> None:
    session.execute(delete(TranscriptionSegment))
    session.execute(delete(Transcription))
    session.execute(delete(Recording))
    session.flush()


def _completed(session, ch, *, ago, audio_ms, processing_ms, started, completed):
    rec, row = recording(session, ch, ago=ago, status="completed")
    rec.duration_ms = audio_ms
    rec.started_at = started
    row.status = "completed"
    row.processing_ms = processing_ms
    row.completed_at = completed
    session.flush()
    return rec, row


def test_T078_metrics_rtf_backlog_and_keeping_up(client, db_session, monkeypatch):
    _wipe(db_session)
    ch = channel(db_session, key="rtf")
    _completed(
        db_session, ch, ago=timedelta(hours=5), audio_ms=3_600_000, processing_ms=3_600_000,
        started=FIXED - timedelta(minutes=30), completed=FIXED - timedelta(minutes=10),
    )
    _completed(
        db_session, ch, ago=timedelta(days=4), audio_ms=999_000, processing_ms=999_000,
        started=FIXED - timedelta(days=3), completed=FIXED - timedelta(hours=30),
    )
    _pending, pending = recording(db_session, ch, ago=timedelta(days=8), status="pending")
    _pending.duration_ms = 41_000
    _pending.started_at = FIXED - timedelta(days=2)
    pending.created_at = FIXED - timedelta(seconds=95)
    db_session.flush()

    def frozen(session, hours):
        return transcription_metrics(session, hours, now=FIXED, workers=1)

    monkeypatch.setattr("api.app.routes.admin.metrics.transcription_metrics", frozen)
    denied = client.get("/api/admin/metrics/transcription")
    assert denied.status_code == 401
    low = client.get("/api/admin/metrics/transcription?hours=0", headers=HEADERS)
    high = client.get("/api/admin/metrics/transcription?hours=169", headers=HEADERS)
    assert low.status_code == 400
    assert high.status_code == 400

    response = client.get("/api/admin/metrics/transcription?hours=1", headers=HEADERS)
    assert response.status_code == 200
    body = response.json()
    assert body["hours"] == 1
    assert body["completed"] == 1
    assert body["audio_seconds"] == 3600
    assert body["processing_seconds"] == 3600
    assert body["rtf"] == 1.0
    assert body["incoming_audio_seconds_per_hour"] == 3600
    assert body["keeping_up"] is False
    assert body["backlog"] == {
        "pending": 1, "pending_audio_seconds": 41, "oldest_pending_age_s": 95,
    }

    slow = db_session.query(Transcription).filter(
        Transcription.processing_ms == 3_600_000,
    ).one()
    slow.processing_ms = 360_000
    db_session.flush()
    caught = client.get("/api/admin/metrics/transcription?hours=1", headers=HEADERS).json()
    assert caught["processing_seconds"] == 360
    assert caught["rtf"] == 0.1
    assert caught["keeping_up"] is True

    db_session.execute(delete(Transcription).where(Transcription.status == "completed"))
    db_session.flush()
    empty = client.get("/api/admin/metrics/transcription", headers=HEADERS).json()
    assert empty["hours"] == 24
    assert empty["completed"] == 0
    assert empty["rtf"] is None
    assert empty["keeping_up"] is None
    assert empty["backlog"]["oldest_pending_age_s"] == 95
