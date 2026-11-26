"""APScheduler：每 5 分鐘匯入與告警；轉錄每 10 秒；每日 03:00 清音訊；每 10 分鐘查磁碟。"""

import logging
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from apscheduler.schedulers.blocking import BlockingScheduler
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from worker.alerts import alert_tick
from worker.config import WorkerSettings
from worker.importer.job import run_import_job
from worker.importer.source import effective_import
from worker.lifecycle.purge import purge_expired_audio
from worker.monitor import check_disk

log = logging.getLogger("radio_timeline.worker")
TAIPEI = ZoneInfo("Asia/Taipei")


def import_tick(factory, cfg: WorkerSettings, trigger: str = "schedule"):
    with factory() as session:
        roots, timezone, _source = effective_import(session, cfg.import_roots)
    out = run_import_job(
        factory, roots, cfg.storage_root, trigger=trigger, import_timezone=timezone,
    )
    log.info("import job %s status=%s tz=%s", out.job_id, out.status, timezone)
    return out


def build_transcription_worker(factory, cfg: WorkerSettings):
    from worker.transcribe.engine import build_engine
    from worker.transcribe.worker import TranscriptionWorker

    model, download_root = cfg.engine_target()
    engine = build_engine(cfg.transcribe_engine, model, download_root=download_root)
    return TranscriptionWorker(factory, engine, cfg.storage_root,
                               concurrency=cfg.transcribe_concurrency)


def transcribe_tick(worker):
    if not getattr(worker, "_recovered", False):  # 第一輪：程序中斷留下的 processing 改回 pending
        n = worker.recover_stale()
        worker._recovered = True
        if n:
            log.warning("reset %d stale processing transcriptions to pending", n)
    for o in worker.tick():
        log.info("transcription %s -> %s", o.transcription_id, o.status)


def purge_tick(factory, cfg: WorkerSettings):
    with factory() as session:
        try:
            result = purge_expired_audio(session, cfg.storage_root)
        except Exception:
            session.rollback()
            log.exception("audio purge failed")
            raise
    log.info("audio purge %s", result)
    return result


def build_scheduler(cfg: WorkerSettings) -> BlockingScheduler:
    factory = sessionmaker(create_engine(cfg.database_url, pool_pre_ping=True))
    sched = BlockingScheduler(timezone="UTC")
    sched.add_job(import_tick, "interval", minutes=cfg.import_interval_minutes,
                  args=[factory, cfg], id="import", max_instances=1, coalesce=True,
                  next_run_time=datetime.now(UTC))  # 啟動即跑一輪
    tw = build_transcription_worker(factory, cfg)
    sched.add_job(transcribe_tick, "interval", seconds=cfg.transcribe_poll_seconds, args=[tw],
                  id="transcribe", max_instances=1, coalesce=True)
    # 掛在既有 radio-worker 行程，不另建 systemd timer。錯過 03:00 的 6 小時內補跑一次。
    sched.add_job(purge_tick, "cron", hour=3, minute=0, timezone=TAIPEI,
                  args=[factory, cfg], id="purge", max_instances=1, coalesce=True,
                  misfire_grace_time=6 * 3600)
    sched.add_job(check_disk, "interval", minutes=10, kwargs={"factory": factory}, id="disk",
                  max_instances=1, coalesce=True)
    sched.add_job(alert_tick, "interval", minutes=5, args=[factory], id="alerts",
                  max_instances=1, coalesce=True)
    return sched
