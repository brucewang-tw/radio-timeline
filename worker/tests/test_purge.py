"""TK-39／T-028：保留天數 14→7 後，下次清除刪超過 7 天的音訊，逐字稿與原檔留下。"""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import delete, func, select

from api.app.models import AuditLog, Setting, Transcription, TranscriptionSegment
from api.tests.factory import channel, recording
from worker.lifecycle.purge import purge_expired_audio, read_retention_days


def _place(tmp, rec, source_name="original.mp3"):
    stored = tmp / "store" / rec.storage_key
    stored.parent.mkdir(parents=True, exist_ok=True)
    stored.write_bytes(b"stored-audio")
    source = tmp / "import" / source_name
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_bytes(b"original-audio")
    rec.source_path = str(source)
    return stored, source


def _audits(s):
    return s.scalars(
        select(AuditLog).where(AuditLog.action == "recording.audio_purged").order_by(AuditLog.id)
    ).all()


def test_T028_retention_7_purges_older_audio_keeps_transcript(db_session, tmp_path):
    row = db_session.get(Setting, "audio_retention_days")
    assert row is not None and row.value == 14
    row.value = 7
    ch = channel(db_session, key="prg")
    old, old_tx = recording(
        db_session, ch, ago=timedelta(days=8), status="completed", text="超過七天的逐字稿",
        segments=((0, 1000, "超過七天的逐字稿"),),
    )
    recent, _ = recording(db_session, ch, ago=timedelta(days=6), status="completed", text="還在")
    gone, _ = recording(db_session, ch, ago=timedelta(days=9), audio_present=False, text="早已清除")
    stored, source = _place(tmp_path, old, "old.mp3")
    recent_file, _ = _place(tmp_path, recent, "recent.mp3")
    already, already_src = _place(tmp_path, gone, "gone.mp3")
    now = datetime.now(UTC)

    result = purge_expired_audio(db_session, tmp_path / "store", now=now)

    assert result == {"purged": 1, "failed": 0, "retention_days": 7}
    db_session.refresh(old)
    db_session.refresh(recent)
    db_session.refresh(gone)
    assert old.audio_present is False and old.audio_purged_at == now
    assert old.status == "ready"
    assert not stored.exists() and source.read_bytes() == b"original-audio"
    assert db_session.get(Transcription, old_tx.id).full_text == "超過七天的逐字稿"
    seg = db_session.scalars(
        select(TranscriptionSegment).where(TranscriptionSegment.transcription_id == old_tx.id)
    ).one()
    assert seg.text == "超過七天的逐字稿"
    assert recent.audio_present is True and recent.audio_purged_at is None and recent_file.is_file()
    assert gone.audio_present is False and already.is_file() and already_src.is_file()
    audits = _audits(db_session)
    assert len(audits) == 1
    assert audits[0].actor == "system" and audits[0].target_type == "recording"
    assert audits[0].summary == {"purged": 1, "failed": 0, "retention_days": 7}
    assert "full_text" not in audits[0].summary
    assert "超過七天" not in str(audits[0].summary)


def test_missing_setting_uses_14_and_does_not_insert(db_session, tmp_path):
    db_session.execute(delete(Setting).where(Setting.key == "audio_retention_days"))
    db_session.flush()
    assert read_retention_days(db_session) == 14
    assert db_session.get(Setting, "audio_retention_days") is None
    ch = channel(db_session, key="def14")
    inside, _ = recording(db_session, ch, ago=timedelta(days=10), text="十天")
    outside, _ = recording(db_session, ch, ago=timedelta(days=15), text="十五天")
    inside_file, inside_src = _place(tmp_path, inside, "in.mp3")
    outside_file, outside_src = _place(tmp_path, outside, "out.mp3")

    result = purge_expired_audio(db_session, tmp_path / "store", now=datetime.now(UTC))

    assert result["retention_days"] == 14 and result["purged"] == 1
    assert db_session.get(Setting, "audio_retention_days") is None
    db_session.refresh(inside)
    db_session.refresh(outside)
    assert inside.audio_present is True and inside_file.is_file() and inside_src.is_file()
    assert outside.audio_present is False and not outside_file.exists() and outside_src.is_file()


def test_boundary_equal_to_cutoff_is_kept(db_session, tmp_path):
    db_session.get(Setting, "audio_retention_days").value = 7
    ch = channel(db_session, key="edge")
    now = datetime(2026, 11, 9, 19, 0, tzinfo=UTC)  # 台北 11/10 03:00
    rec, _ = recording(db_session, ch, text="剛好")
    rec.started_at = now - timedelta(days=7)
    rec.ended_at = rec.started_at + timedelta(seconds=8)
    stored, source = _place(tmp_path, rec)
    db_session.flush()

    result = purge_expired_audio(db_session, tmp_path / "store", now=now)

    assert result["purged"] == 0
    db_session.refresh(rec)
    assert rec.audio_present is True and stored.is_file() and source.is_file()


def test_delete_failure_retries_next_run(db_session, tmp_path):
    db_session.get(Setting, "audio_retention_days").value = 7
    ch = channel(db_session, key="fail")
    blocked, _ = recording(db_session, ch, ago=timedelta(days=8), text="刪不掉")
    # 目錄無法 unlink，本輪記失敗、維持 audio_present，下一輪檔案改成一般檔後才清掉。
    stored = tmp_path / "store" / blocked.storage_key
    stored.mkdir(parents=True)
    source = tmp_path / "import" / "blocked.mp3"
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_bytes(b"original-audio")
    blocked.source_path = str(source)
    db_session.flush()

    first = purge_expired_audio(db_session, tmp_path / "store", now=datetime.now(UTC))
    assert first == {"purged": 0, "failed": 1, "retention_days": 7}
    db_session.refresh(blocked)
    assert blocked.audio_present is True and blocked.audio_purged_at is None
    assert source.is_file()

    for child in stored.iterdir():
        child.unlink()
    stored.rmdir()
    stored.write_bytes(b"stored-audio")
    second = purge_expired_audio(db_session, tmp_path / "store", now=datetime.now(UTC))
    assert second["purged"] == 1 and second["failed"] == 0
    db_session.refresh(blocked)
    assert blocked.audio_present is False and not stored.exists() and source.is_file()
    n_audits = db_session.scalar(
        select(func.count())
        .select_from(AuditLog)
        .where(AuditLog.action == "recording.audio_purged")
    )
    assert n_audits == 2


def test_purge_scheduled_at_taipei_0300():
    from apscheduler.triggers.cron import CronTrigger

    from worker.config import WorkerSettings
    from worker.scheduler import build_scheduler

    sched = build_scheduler(WorkerSettings(
        "postgresql+psycopg://x@localhost/x", ["/audio"], "/tmp/radio-store",
    ))
    job = sched.get_job("purge")
    assert isinstance(job.trigger, CronTrigger)
    assert str(job.trigger.timezone) == "Asia/Taipei"
    assert job.max_instances == 1 and job.coalesce
    start = datetime(2026, 11, 9, 12, 0, tzinfo=ZoneInfo("Asia/Taipei"))
    nxt = job.trigger.get_next_fire_time(None, start)
    local = nxt.astimezone(ZoneInfo("Asia/Taipei"))
    assert (local.hour, local.minute, local.date().isoformat()) == (3, 0, "2026-11-10")
    assert sched.get_job("import") is not None and sched.get_job("transcribe") is not None
