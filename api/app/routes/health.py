"""GET /api/health（Spec 7.1／T-032；DB 失敗回 503）。"""

import logging
from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from sqlalchemy import func, select

from api.app.db import DbSession
from api.app.disk import DISK_WARN_PCT, disk_used_pct
from api.app.models import AlertEvent, ImportJob, Recording, Transcription
from api.app.timefmt import iso

router = APIRouter()
log = logging.getLogger("radio.api")

# 專案根目錄的 VERSION。git archive 部署會把這個檔放在 /opt/radio-timeline。
_VERSION_FILE = Path(__file__).resolve().parents[3] / "VERSION"


def read_version() -> str:
    """讀 VERSION。檔案不存在、讀不到或是空白時回 unknown，不讓 health 失敗。"""
    try:
        text = _VERSION_FILE.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError):
        return "unknown"
    return text or "unknown"


@router.get("/api/health")
def health(s: DbSession):
    disk = disk_used_pct()
    version = read_version()
    try:
        counts = dict(s.execute(select(Transcription.status, func.count())
                                .where(Transcription.status.in_(["pending", "failed"]))
                                .group_by(Transcription.status)).all())
        last = s.scalar(select(func.max(ImportJob.finished_at)))
        last_recording = s.scalar(
            select(func.max(Recording.started_at)).where(Recording.is_test.is_(False))
        )
        open_alerts = s.scalar(
            select(func.count()).select_from(AlertEvent).where(AlertEvent.resolved_at.is_(None))
        ) or 0
    except Exception as exc:  # DB 斷線等
        log.warning("health db check failed: %s", type(exc).__name__)
        return JSONResponse({"status": "error", "version": version, "db": "error",
                             "disk_used_pct": disk, "queue": None, "last_import_at": None,
                             "last_recording_at": None, "open_alerts": None}, 503)
    disk_warn = disk is not None and disk >= DISK_WARN_PCT
    status = "warn" if disk_warn or open_alerts > 0 else "ok"
    return {"status": status, "version": version, "db": "ok", "disk_used_pct": disk,
            "queue": {"pending": counts.get("pending", 0), "failed": counts.get("failed", 0)},
            "last_import_at": iso(last),
            "last_recording_at": iso(last_recording),
            "open_alerts": open_alerts}
