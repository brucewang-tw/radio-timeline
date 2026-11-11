"""一次匯入工作：TK-07 掃描 → TK-08 去重 → TK-09 匯入，寫 import_jobs（Spec 4.5、5.3、6.2）。

狀態：running → succeeded｜partial（有失敗檔；DIR_DATE_MISMATCH 警告不算）｜failed（整體錯誤，
如掛載點不存在）。同時間只允許一個 running：以 PostgreSQL advisory lock 保證，拿不到鎖則本輪跳過。
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import text, update
from sqlalchemy.orm import Session

from api.app.models import ImportJob
from worker.importer.dedupe import decide_all
from worker.importer.ingest import import_one
from worker.importer.scanner import db_channel_lookup, db_known_source, scan

LOCK_KEY = 7_420_001  # pg_advisory_lock key for import jobs
MAX_ERRORS = 200
WARNINGS = {"DIR_DATE_MISMATCH"}


@dataclass(frozen=True)
class JobOutcome:
    job_id: uuid.UUID | None  # None = 已有 running，本輪跳過
    status: str


def _now() -> datetime:
    return datetime.now(UTC)


def run_import_job(session_factory: Callable[[], Session], roots: Sequence[str],
                   storage_root: str, *, trigger: str = "schedule",
                   now: float | None = None, import_timezone: str = "UTC") -> JobOutcome:
    lock_s = session_factory()
    try:
        got = lock_s.execute(text("SELECT pg_try_advisory_lock(:k)"), {"k": LOCK_KEY}).scalar()
        lock_s.commit()  # session 層級鎖，跨交易持有至 unlock
        if not got:
            return JobOutcome(None, "skipped")
        try:
            return _run_locked(
                session_factory, list(roots), storage_root, trigger, now, import_timezone,
            )
        finally:
            lock_s.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": LOCK_KEY})
            lock_s.commit()
    finally:
        lock_s.close()


def _run_locked(session_factory, roots, storage_root, trigger, now, import_timezone) -> JobOutcome:
    with session_factory() as s:
        # 拿到鎖時仍為 running 的列必為先前程序中斷殘留 → 標 failed
        s.execute(update(ImportJob).where(ImportJob.status == "running")
                  .values(status="failed", finished_at=_now()))
        job = ImportJob(trigger=trigger, status="running", scan_roots=roots, started_at=_now())
        s.add(job)
        s.commit()
        job_id = job.id

        errors: list[dict] = []
        failed_paths: set[str] = set()

        def err(path, reason, message=""):
            if reason not in WARNINGS:
                failed_paths.add(path)
            if len(errors) < MAX_ERRORS:
                errors.append({"path": path, "reason": reason, "message": message})

        def finish(status, **counts):
            j = s.get(ImportJob, job_id)
            j.status, j.finished_at, j.errors = status, _now(), errors
            for k, v in counts.items():
                setattr(j, k, v)
            s.commit()
            return JobOutcome(job_id, status)

        try:
            missing = [r for r in roots if not Path(r).is_dir()]
            if missing:
                for r in missing:
                    err(r, "IO_ERROR", "scan root not found or not a directory")
                return finish("failed")

            sr = scan(roots, known_source=db_known_source(s), channel_lookup=db_channel_lookup(s),
                      now=now, import_timezone=import_timezone)
            for e in sr.errors:
                err(e.path, e.reason, e.message)
            dd = decide_all(s, sr.candidates)
            s.commit()  # update_path 寫入
            for e in dd.errors:
                err(e.path, e.reason, e.message)

            imported = 0
            for d in dd.of("new"):
                r = import_one(s, d, storage_root, import_job_id=job_id)
                if r.kind == "imported":
                    s.commit()
                    imported += 1
                else:
                    s.rollback()
                    err(r.path, r.reason, r.message)
            skipped = (len(sr.skipped_known) + len(sr.skipped_too_new)
                       + len(dd.of("skip")) + len(dd.of("update_path")))
            status = "partial" if failed_paths else "succeeded"
            return finish(status, files_seen=sr.files_seen, files_imported=imported,
                          files_skipped=skipped, files_failed=len(failed_paths))
        except Exception as exc:  # 整體錯誤
            s.rollback()
            err("*", "IO_ERROR" if isinstance(exc, OSError) else "INTERNAL",
                f"{type(exc).__name__}: {exc}")
            return finish("failed")
