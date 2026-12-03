"""容量估算（TK-58）。只讀錄音與磁碟，不寫資料庫。

每日 MB ＝ 頻道每日錄音秒數 × 位元率 kbps ÷ 8 ÷ 1000。
實作等同於樣本位元組 ÷ 跨度天數 ÷ 1_000_000（十進位 MB）。
推算音訊 ＝ 每日 MB × 保留天數。
穩態磁碟用量 ＝ 目前已用 − 目前音訊檔 ＋ 推算音訊。
跨度不足要求的天數，或沒有真實錄音時，sample_sufficient 為 false。
"""

from __future__ import annotations

import shutil
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from api.app.disk import DISK_WARN_PCT
from api.app.models import Channel, Recording

MB = 1_000_000


def disk_snapshot(path: str) -> tuple[int, int] | None:
    try:
        usage = shutil.disk_usage(path)
    except OSError:
        return None
    if usage.total <= 0:
        return None
    return usage.total, usage.used


def estimate(
    session: Session,
    storage_root: str,
    *,
    retention_days: int,
    days: int = 7,
    now: datetime | None = None,
    disk: tuple[int, int] | None = None,
) -> dict:
    moment = now or datetime.now(UTC)
    if moment.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    # 視窗起點再留 1 小時，避免查詢當下把剛好滿 N 天的錄音排除。
    cutoff = moment - timedelta(days=days, hours=1)
    rows = session.execute(
        select(Recording, Channel.channel_key, Channel.name)
        .join(Channel, Channel.id == Recording.channel_id)
        .where(
            Recording.is_test.is_(False),
            Recording.started_at >= cutoff,
            Recording.started_at <= moment,
        )
        .order_by(Channel.channel_key, Recording.started_at)
    ).all()
    root = Path(storage_root)
    measured = _measure(rows, root)
    span_days = 0.0
    if measured:
        earliest = min(item["started_at"] for item in measured)
        span_days = max(0.0, (moment - earliest).total_seconds() / 86400)
    sample_sufficient = bool(measured) and span_days + (1 / 24) >= days
    divisor = span_days if span_days > 0 else 1.0
    channels = _channels(measured, divisor)
    total_bytes = sum(item["bytes"] for item in measured)
    daily_bytes = total_bytes / divisor
    daily_mb = round(daily_bytes / MB, 2)
    estimated_total_mb = round(daily_mb * retention_days, 2)
    current_audio = _current_audio_bytes(session, root)
    snapshot = disk_snapshot(storage_root) if disk is None else disk
    projected, over = _project(snapshot, current_audio, estimated_total_mb)
    return {
        "sample_sufficient": sample_sufficient,
        "window_days": days,
        "span_days": round(span_days, 2),
        "retention_days": retention_days,
        "channels": channels,
        "daily_mb": daily_mb,
        "estimated_total_mb": estimated_total_mb,
        "estimated_total_gb": round(estimated_total_mb / 1000, 3),
        "current_audio_bytes": current_audio,
        "disk_total_bytes": None if snapshot is None else snapshot[0],
        "disk_used_bytes": None if snapshot is None else snapshot[1],
        "projected_disk_used_pct": projected,
        "over_threshold": over,
        "threshold_note": _threshold_note(snapshot, daily_bytes),
        "days_to_threshold": _days_to_threshold(snapshot, daily_bytes),
        "used_bitrate_estimate": any(item["estimated"] for item in measured),
    }


def format_report(report: dict) -> str:
    lines = []
    if report["sample_sufficient"]:
        lines.append(f"樣本：近 {report['window_days']} 天，跨度 {report['span_days']:.2f} 天")
    else:
        lines.append(
            f"樣本不足：近 {report['window_days']} 天的真實錄音跨度為 {report['span_days']:.2f} 天"
        )
    if report["used_bitrate_estimate"]:
        lines.append("部分音檔不在磁碟上，已用可讀檔案的平均位元率估算")
    lines.append("每頻道每日 MB：")
    if report["channels"]:
        for item in report["channels"]:
            lines.append(f"  {item['channel_key']} {item['name']} {item['daily_mb']:.2f}")
    else:
        lines.append("  （沒有真實錄音）")
    lines.append(f"總計每日 MB：{report['daily_mb']:.2f}")
    lines.append(
        f"保留 {report['retention_days']} 天推算音訊："
        f"{report['estimated_total_mb']:.2f} MB（{report['estimated_total_gb']:.3f} GB）"
    )
    pct = report["projected_disk_used_pct"]
    if pct is None:
        lines.append("無法讀取磁碟，不能推算占比")
    else:
        mark = "，已達或超過 85%" if report["over_threshold"] else ""
        lines.append(f"推算磁碟占比：{pct:.1f}%{mark}")
    note = report["threshold_note"]
    if note:
        lines.append(f"距離 85%：{note}")
    else:
        lines.append(f"距離 85%：尚餘 {report['days_to_threshold']:.1f} 天")
    return "\n".join(lines)


def _measure(rows, root: Path) -> list[dict]:
    draft = []
    known_bytes = 0
    known_seconds = 0.0
    for recording, key, name in rows:
        size = _on_disk(root, recording.storage_key)
        seconds = max(0, recording.duration_ms) / 1000
        draft.append({
            "channel_key": key,
            "name": name,
            "started_at": recording.started_at,
            "seconds": seconds,
            "disk_bytes": size,
            "file_size": recording.file_size or 0,
        })
        if size is not None and seconds > 0:
            known_bytes += size
            known_seconds += seconds
    rate = (known_bytes / known_seconds) if known_seconds > 0 else None
    measured = []
    for item in draft:
        size = item["disk_bytes"]
        estimated = False
        if size is None and rate is not None and item["seconds"] > 0:
            size = int(round(rate * item["seconds"]))
            estimated = True
        elif size is None and item["file_size"] > 0:
            size = item["file_size"]
            estimated = True
        if size is None:
            continue
        measured.append({
            "channel_key": item["channel_key"],
            "name": item["name"],
            "started_at": item["started_at"],
            "bytes": size,
            "estimated": estimated,
        })
    return measured


def _channels(measured: list[dict], divisor: float) -> list[dict]:
    grouped: dict[str, dict] = {}
    for item in measured:
        slot = grouped.setdefault(item["channel_key"], {"name": item["name"], "bytes": 0})
        slot["bytes"] += item["bytes"]
    return [
        {
            "channel_key": key,
            "name": grouped[key]["name"],
            "daily_mb": round(grouped[key]["bytes"] / divisor / MB, 2),
        }
        for key in sorted(grouped)
    ]


def _current_audio_bytes(session: Session, root: Path) -> int:
    rows = session.scalars(select(Recording).where(Recording.is_test.is_(False))).all()
    total = 0
    for recording in rows:
        size = _on_disk(root, recording.storage_key)
        if size is not None:
            total += size
    return total


def _on_disk(root: Path, key: str | None) -> int | None:
    if not key or Path(key).is_absolute() or ".." in Path(key).parts:
        return None
    path = root / key
    try:
        if path.is_file():
            return path.stat().st_size
    except OSError:
        return None
    return None


def _project(snapshot: tuple[int, int] | None, current_audio: int, estimated_mb: float):
    if snapshot is None:
        return None, False
    total, used = snapshot
    projected = used - current_audio + estimated_mb * MB
    if projected < 0:
        projected = 0
    pct = round(projected / total * 100, 1)
    return pct, pct >= DISK_WARN_PCT


def _threshold_note(snapshot: tuple[int, int] | None, daily_bytes: float) -> str | None:
    if snapshot is None:
        return "無法讀取磁碟"
    total, used = snapshot
    if total <= 0 or used / total * 100 >= DISK_WARN_PCT:
        return "目前已達或超過 85%"
    if daily_bytes <= 0:
        return "每日增量為 0"
    return None


def _days_to_threshold(snapshot: tuple[int, int] | None, daily_bytes: float) -> float | None:
    if snapshot is None or _threshold_note(snapshot, daily_bytes) is not None:
        return None
    total, used = snapshot
    headroom = total * (DISK_WARN_PCT / 100) - used
    if headroom <= 0 or daily_bytes <= 0:
        return None
    return round(headroom / daily_bytes, 1)
