"""audio-reconcile：不加 --apply 不改資料；加了才標缺檔並寫一筆 audit。"""

from datetime import timedelta

from sqlalchemy import select

from api.app.models import AuditLog
from api.tests.factory import channel, recording
from worker.lifecycle.reconcile import reconcile_missing_audio


def test_reconcile_without_apply_does_not_change(db_session, tmp_path):
    ch = channel(db_session, key="recn")
    missing, _ = recording(db_session, ch, ago=timedelta(hours=3), storage_key="missing/a.mp3")
    present, _ = recording(
        db_session, ch, ago=timedelta(hours=2), storage_key="present/b.mp3",
    )
    stored = tmp_path / "present" / "b.mp3"
    stored.parent.mkdir()
    stored.write_bytes(b"audio")
    already, _ = recording(
        db_session, ch, ago=timedelta(hours=1), storage_key="gone/c.mp3", audio_present=False,
    )

    result = reconcile_missing_audio(db_session, tmp_path, apply=False)

    db_session.refresh(missing)
    db_session.refresh(present)
    db_session.refresh(already)
    assert result["count"] == 1 and result["applied"] is False
    assert result["items"][0]["storage_key"] == "missing/a.mp3"
    assert missing.audio_present is True
    assert present.audio_present is True
    assert already.audio_present is False
    audits = db_session.scalars(
        select(AuditLog).where(AuditLog.action == "recording.audio_missing")
    ).all()
    assert audits == []


def test_reconcile_apply_marks_missing_and_writes_one_audit(db_session, tmp_path):
    ch = channel(db_session, key="reca")
    missing, _ = recording(db_session, ch, ago=timedelta(hours=3), storage_key="missing/a.mp3")
    present, _ = recording(db_session, ch, ago=timedelta(hours=2), storage_key="present/b.mp3")
    stored = tmp_path / "present" / "b.mp3"
    stored.parent.mkdir()
    stored.write_bytes(b"audio")

    result = reconcile_missing_audio(db_session, tmp_path, apply=True)

    db_session.refresh(missing)
    db_session.refresh(present)
    assert result == {
        "count": 1,
        "applied": True,
        "items": [{
            "channel_key": "reca",
            "started_at": result["items"][0]["started_at"],
            "storage_key": "missing/a.mp3",
        }],
    }
    assert missing.audio_present is False
    assert present.audio_present is True
    audits = db_session.scalars(
        select(AuditLog).where(AuditLog.action == "recording.audio_missing")
    ).all()
    assert len(audits) == 1
    assert audits[0].actor == "system"
    assert audits[0].summary == {"count": 1}
