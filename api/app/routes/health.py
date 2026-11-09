"""GET /api/health（Spec 7.1／T-032；DB 失敗回 503）。"""

import logging

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from sqlalchemy import func, select

from api.app.db import DbSession
from api.app.disk import DISK_WARN_PCT, disk_used_pct
from api.app.models import ImportJob, Transcription
from api.app.timefmt import iso

router = APIRouter()
log = logging.getLogger("radio.api")


@router.get("/api/health")
def health(s: DbSession):
    disk = disk_used_pct()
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
