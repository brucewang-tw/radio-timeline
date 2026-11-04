"""APScheduler：每 5 分鐘匯入一次（Spec 9，Q-15）。已有 running 時由 job 層 advisory lock 跳過。"""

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


def build_scheduler(cfg: WorkerSettings) -> BlockingScheduler:
    factory = sessionmaker(create_engine(cfg.database_url, pool_pre_ping=True))
    sched = BlockingScheduler(timezone="UTC")
    sched.add_job(import_tick, "interval", minutes=cfg.import_interval_minutes,
                  args=[factory, cfg], id="import", max_instances=1, coalesce=True,
                  next_run_time=datetime.now(UTC))  # 啟動即跑一輪
    return sched
