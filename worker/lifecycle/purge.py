"""每日音訊清除（TK-39，Spec 9／10、SDD 8.2／8.3）。

刪 STORAGE_ROOT 裡過期且 audio_present 的複本。不刪匯入目錄原檔，不刪逐字稿。
保留天數讀 settings.audio_retention_days；沒有該列就用 14，不補寫。
每輪只寫一筆 actor=system、action=recording.audio_purged。
"""

from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from api.app.audit import write_audit
from api.app.models import Recording, Setting

RETENTION_KEY = "audio_retention_days"
DEFAULT_RETENTION_DAYS = 14


def read_retention_days(session: Session) -> int:
    """與 TK-36 的讀取預設相同：缺列回 14，不插入。"""
    row = session.get(Setting, RETENTION_KEY)
    if row is None:
        return DEFAULT_RETENTION_DAYS
    value = row.value
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 365:
        raise ValueError(f"invalid {RETENTION_KEY}: {value!r}")
    return value


def purge_expired_audio(
    session: Session,
    storage_root: str | Path,
    *,
    now: datetime | None = None,
) -> dict:
    """清除 started_at < now - retention_days 且 audio_present 的內部音訊。

    刪檔失敗的列維持 audio_present，留給下一輪。回傳本輪摘要。
    """
    moment = now or datetime.now(UTC)
    if moment.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    days = read_retention_days(session)
    cutoff = moment - timedelta(days=days)
    rows = session.scalars(
        select(Recording)
        .where(Recording.audio_present.is_(True), Recording.started_at < cutoff)
        .order_by(Recording.started_at)
    ).all()
    root = Path(storage_root)
    purged = 0
    failed = 0
    for rec in rows:
        path = _storage_file(root, rec.storage_key)
        if path is None:
            failed += 1
            continue
        try:
            path.unlink(missing_ok=True)
        except OSError:
            failed += 1
            continue
        rec.audio_present = False
        rec.audio_purged_at = moment
        purged += 1
    summary = {"purged": purged, "failed": failed, "retention_days": days}
    write_audit(
        session,
        actor="system",
        action="recording.audio_purged",
        target_type="recording",
        summary=summary,
    )
    session.commit()
    return summary


def _storage_file(root: Path, key: str | None) -> Path | None:
    """只允許 STORAGE_ROOT 裡面的相對路徑，避免刪到匯入目錄或其他位置。"""
    if not key or Path(key).is_absolute() or ".." in Path(key).parts:
        return None
    base = root.resolve()
    path = (base / key).resolve()
    try:
        path.relative_to(base)
    except ValueError:
        return None
    return path
