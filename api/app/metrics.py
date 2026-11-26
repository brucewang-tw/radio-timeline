"""轉錄吞吐量（TK-57）。

rtf ＝ processing_seconds / audio_seconds。沒有完成筆數或音訊秒數為 0 時 rtf 是 null。
keeping_up ＝ rtf × incoming_audio_seconds_per_hour < 3600 × TRANSCRIBE_CONCURRENCY。
rtf 為 null（樣本不足）時 keeping_up 也是 null。
秒數四捨五入成整數後再算 rtf。積壓沒有 pending 時 oldest_pending_age_s 為 0。
"""

from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from api.app.models import Recording, Transcription


def concurrency() -> int:
    raw = os.environ.get("TRANSCRIBE_CONCURRENCY", "1").strip()
    try:
        value = int(raw)
    except ValueError:
        return 1
    return value if value > 0 else 1


def _seconds(ms: int) -> int:
    return int(round(ms / 1000))


def pending_backlog(session: Session, now: datetime) -> dict[str, int]:
    rows = session.execute(
        select(Transcription.created_at, Recording.duration_ms)
        .join(Recording, Recording.id == Transcription.recording_id)
        .where(Transcription.status == "pending")
    ).all()
    if not rows:
        return {"pending": 0, "pending_audio_seconds": 0, "oldest_pending_age_s": 0}
    audio_ms = sum(duration or 0 for _, duration in rows)
    oldest = min(created for created, _ in rows)
    age = max(0, int((now - oldest).total_seconds()))
    return {
        "pending": len(rows),
        "pending_audio_seconds": _seconds(audio_ms),
        "oldest_pending_age_s": age,
    }


def transcription_metrics(
    session: Session,
    hours: int,
    *,
    now: datetime | None = None,
    workers: int | None = None,
) -> dict:
    moment = now or datetime.now(UTC)
    cutoff = moment - timedelta(hours=hours)
    done = session.execute(
        select(Transcription.processing_ms, Recording.duration_ms)
        .join(Recording, Recording.id == Transcription.recording_id)
        .where(
            Transcription.status == "completed",
            Transcription.completed_at.is_not(None),
            Transcription.completed_at >= cutoff,
        )
    ).all()
    audio_ms = sum(duration or 0 for _, duration in done)
    processing_ms = sum(ms or 0 for ms, _ in done)
    audio_seconds = _seconds(audio_ms)
    processing_seconds = _seconds(processing_ms)
    incoming_total = session.execute(
        select(Recording.duration_ms).where(Recording.started_at >= cutoff)
    ).scalars().all()
    incoming_seconds = _seconds(sum(incoming_total))
    incoming_per_hour = int(round(incoming_seconds / hours)) if hours else 0
    if not done or audio_seconds == 0:
        rtf = None
        keeping = None
    else:
        rtf = round(processing_seconds / audio_seconds, 4)
        limit = 3600 * (concurrency() if workers is None else workers)
        keeping = rtf * incoming_per_hour < limit
    return {
        "hours": hours,
        "completed": len(done),
        "audio_seconds": audio_seconds,
        "processing_seconds": processing_seconds,
        "rtf": rtf,
        "backlog": pending_backlog(session, moment),
        "incoming_audio_seconds_per_hour": incoming_per_hour,
        "keeping_up": keeping,
    }
