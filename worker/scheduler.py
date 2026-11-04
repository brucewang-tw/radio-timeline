"""APScheduler：每 5 分鐘匯入（Spec 9，Q-15）；轉錄 worker 每 10 秒輪詢（TK-13）。"""

import logging
from datetime import UTC, datetime

from apscheduler.schedulers.blocking import BlockingScheduler
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from worker.config import WorkerSettings
from worker.importer.job import run_import_job

log = logging.getLogger("radio_timeline.worker")


def import_tick(factory, cfg: WorkerSettings, trigger: str = "schedule"):
    out = run_import_job(factory, cfg.import_roots, cfg.storage_root, trigger=trigger)
    log.info("import job %s status=%s", out.job_id, out.status)
    return out


def build_transcription_worker(factory, cfg: WorkerSettings):
    from worker.transcribe.engine import build_engine
    from worker.transcribe.worker import TranscriptionWorker

    return TranscriptionWorker(factory, build_engine(cfg.transcribe_engine, cfg.transcribe_model),
                               cfg.storage_root, concurrency=cfg.transcribe_concurrency)


def transcribe_tick(worker):
    if not getattr(worker, "_recovered", False):  # 第一輪：程序中斷留下的 processing 改回 pending
        n = worker.recover_stale()
        worker._recovered = True
        if n:
            log.warning("reset %d stale processing transcriptions to pending", n)
    for o in worker.tick():
        log.info("transcription %s -> %s", o.transcription_id, o.status)


def build_scheduler(cfg: WorkerSettings) -> BlockingScheduler:
    factory = sessionmaker(create_engine(cfg.database_url, pool_pre_ping=True))
    sched = BlockingScheduler(timezone="UTC")
    sched.add_job(import_tick, "interval", minutes=cfg.import_interval_minutes,
                  args=[factory, cfg], id="import", max_instances=1, coalesce=True,
                  next_run_time=datetime.now(UTC))  # 啟動即跑一輪
    tw = build_transcription_worker(factory, cfg)
    sched.add_job(transcribe_tick, "interval", seconds=cfg.transcribe_poll_seconds, args=[tw],
                  id="transcribe", max_instances=1, coalesce=True)
    return sched
