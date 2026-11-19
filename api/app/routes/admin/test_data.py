"""管理端測試資料計數與一鍵刪除（TK-48）。"""

from fastapi import APIRouter

from api.app.actor import Actor
from api.app.db import DbSession
from api.app.errors import ApiError
from api.app.test_data import CONFIRM, purge, summarize

_CONFIRM_MSG = "confirm 必須是 DELETE-TEST-DATA"


def mount(router: APIRouter) -> None:
    @router.get("/test-data")
    def get_test_data(s: DbSession):
        return summarize(s)

    @router.delete("/test-data")
    def delete_test_data(body: dict, s: DbSession, actor: Actor):
        if not isinstance(body, dict) or body.get("confirm") != CONFIRM:
            raise ApiError(400, _CONFIRM_MSG, {"field": "confirm"})
        return purge(s, actor=actor)
