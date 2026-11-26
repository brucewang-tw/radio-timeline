"""每 5 分鐘告警檢查（TK-56）。磁碟門檻仍由每 10 分鐘的 check_disk 送出。"""

from __future__ import annotations

import hashlib
import logging
import os
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from api.app.alerts import apply_alert, env_int, load_channels, repeat_minutes, stale_minutes
from api.app.models import AlertEvent, Channel, ImportJob, Recording

log = logging.getLogger("radio.alerts")


def alert_tick(factory) -> None:
    with factory() as session:
        try:
            run_checks(session)
            session.commit()
        except Exception as exc:
            session.rollback()
            log.warning("alert check failed: %s", type(exc).__name__)


def run_checks(
    session: Session,
    *,
    now: datetime | None = None,
    roots: list[str] | None = None,
    channels=None,
    stale_after: int | None = None,
    repeat: int | None = None,
    backlog_after: int | None = None,
) -> None:
    moment = now or datetime.now(UTC)
    pipes = load_channels() if channels is None else channels
    every = repeat_minutes() if repeat is None else repeat
    window = stale_minutes() if stale_after is None else stale_after
    if backlog_after is None:
        backlog_minutes = env_int("BACKLOG_ALERT_MINUTES", 60)
    else:
        backlog_minutes = backlog_after
    if roots is None:
        from worker.importer.source import effective_import

        roots, _, _ = effective_import(session)
    check_sources(session, roots, moment, pipes, every)
    check_stale(session, moment, pipes, every, window)
    check_job_failed(session, moment, pipes, every)
    check_backlog(session, moment, pipes, every, backlog_minutes)


def check_sources(session, roots, now, channels, repeat: int) -> None:
    seen: set[str] = set()
    for path in roots:
        key = source_alert_key(path)
        seen.add(key)
        readable = path_readable(path)
        apply_alert(
            session, key=key, active=not readable, level="error",
            message=f"匯入目錄無法讀取：{path}",
            now=now, channels=channels, repeat=repeat,
        )
    open_rows = session.scalars(
        select(AlertEvent).where(
            AlertEvent.resolved_at.is_(None),
            AlertEvent.alert_key.like("import.source_unreadable:%"),
        )
    ).all()
    for row in open_rows:
        if row.alert_key in seen:
            continue
        apply_alert(
            session, key=row.alert_key, active=False, level=row.level, message=row.message,
            now=now, channels=channels, repeat=repeat,
        )


def check_stale(session, now, channels, repeat: int, minutes: int) -> None:
    active = session.scalars(select(Channel).where(Channel.is_active.is_(True))).all()
    last = session.scalar(
        select(func.max(Recording.started_at)).where(Recording.is_test.is_(False))
    )
    if not active:
        apply_alert(
            session, key="import.stale", active=False, level="warn",
            message="沒有啟用中的頻道", now=now, channels=channels, repeat=repeat,
        )
        return
    if last is not None:
        stale = now - last > timedelta(minutes=minutes)
        message = f"已超過 {minutes} 分鐘沒有新的真實錄音"
    else:
        earliest = min(row.created_at for row in active)
        stale = now - earliest > timedelta(minutes=minutes)
        message = f"啟用後已超過 {minutes} 分鐘，尚無真實錄音"
    apply_alert(
        session, key="import.stale", active=stale, level="warn", message=message,
        now=now, channels=channels, repeat=repeat,
    )


def check_job_failed(session, now, channels, repeat: int) -> None:
    job = session.scalar(
        select(ImportJob).order_by(
            ImportJob.started_at.desc().nulls_last(), ImportJob.id.desc(),
        )
    )
    failed = job is not None and job.status == "failed"
    apply_alert(
        session, key="import.job_failed", active=failed, level="error",
        message="最近一次匯入失敗", now=now, channels=channels, repeat=repeat,
    )


def check_backlog(session, now, channels, repeat: int, minutes: int) -> None:
    from api.app.metrics import pending_backlog

    age = pending_backlog(session, now)["oldest_pending_age_s"]
    waiting = age > minutes * 60
    apply_alert(
        session, key="transcribe.backlog", active=waiting, level="warn",
        message=f"最舊待轉錄已等待超過 {minutes} 分鐘",
        now=now, channels=channels, repeat=repeat,
    )


def raise_disk(
    session, pct: float | None, *, now=None, channels=None, repeat: int | None = None,
) -> None:
    from api.app.disk import DISK_WARN_PCT

    moment = now or datetime.now(UTC)
    pipes = load_channels() if channels is None else channels
    every = repeat_minutes() if repeat is None else repeat
    high = pct is not None and pct >= DISK_WARN_PCT
    if high:
        message = f"磁碟使用率 {pct:.1f}%，已達 {DISK_WARN_PCT:.0f}%"
    else:
        message = f"磁碟使用率已低於 {DISK_WARN_PCT:.0f}%"
    apply_alert(
        session, key="disk.high", active=high, level="warn", message=message,
        now=moment, channels=pipes, repeat=every,
    )


def source_alert_key(path: str) -> str:
    key = f"import.source_unreadable:{path}"
    if len(key) <= 255:
        return key
    digest = hashlib.sha256(path.encode()).hexdigest()[:16]
    return f"import.source_unreadable:{digest}"


def path_readable(path: str) -> bool:
    try:
        return os.path.isdir(path) and os.access(path, os.R_OK | os.X_OK)
    except OSError:
        return False
