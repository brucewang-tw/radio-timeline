"""GET /api/admin/metrics/transcription（TK-57）。"""

from fastapi import APIRouter

from api.app.db import DbSession
from api.app.errors import ApiError
from api.app.metrics import transcription_metrics


def mount(router: APIRouter) -> None:
    @router.get("/metrics/transcription")
    def transcription(s: DbSession, hours: int = 24):
        if hours < 1 or hours > 168:
            raise ApiError(400, "hours 必須介於 1 到 168", {"field": "hours"})
        return transcription_metrics(s, hours)
