"""GET /api/health（Spec 7.1；DB 失敗回 503，T-045）。"""

import logging
import shutil

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from sqlalchemy import func, select

from api.app.config import storage_root
from api.app.db import DbSession
from api.app.models import ImportJob, Transcription
from api.app.timefmt import iso

router = APIRouter()
log = logging.getLogger("radio.api")
DISK_WARN_PCT = 85.0


def _disk_pct() -> float | None:
    try:
        u = shutil.disk_usage(storage_root())
    except OSError:
        return None
    return round(u.used / u.total * 100, 1)


@router.get("/api/health")
def health(s: DbSession):
    disk = _disk_pct()
    try:
        counts = dict(s.execute(select(Transcription.status, func.count())
                                .where(Transcription.status.in_(["pending", "failed"]))
                                .group_by(Transcription.status)).all())
        last = s.scalar(select(func.max(ImportJob.finished_at)))
    except Exception as exc:  # DB 斷線等
        log.warning("health db check failed: %s", type(exc).__name__)
        return JSONResponse({"status": "error", "db": "error", "disk_used_pct": disk,
                             "queue": None, "last_import_at": None}, 503)
    status = "warn" if disk is not None and disk >= DISK_WARN_PCT else "ok"
    return {"status": status, "db": "ok", "disk_used_pct": disk,
            "queue": {"pending": counts.get("pending", 0), "failed": counts.get("failed", 0)},
            "last_import_at": iso(last)}
