"""管理端保留天數（TK-36，Spec 4.6／7.2／10）。

讀寫既有 settings.audio_retention_days（json 數字，預設 14）。不改表結構，也不做清除排程。
成功的 PUT 在同一筆交易寫 audit，summary 為 {"from", "to"}。
"""

from datetime import UTC, datetime
from ipaddress import ip_address

from fastapi import APIRouter, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from api.app.actor import Actor
from api.app.audit import write_audit
from api.app.db import DbSession
from api.app.errors import ApiError
from api.app.models import Setting
from api.app.timefmt import iso

KEY = "audio_retention_days"
MIN_DAYS = 1
MAX_DAYS = 365
_RANGE_MSG = "retention_days 必須介於 1 到 365"


def mount(router: APIRouter) -> None:
    """掛到已套用 require_actor 的 admin router。"""

    @router.get("/settings/retention")
    def get_retention(s: DbSession):
        row = s.get(Setting, KEY)
        if row is None:
            return {
                "retention_days": 14, "min": MIN_DAYS, "max": MAX_DAYS,
                "updated_at": None, "updated_by": None,
            }
        return _out(row)

    @router.put("/settings/retention")
    def put_retention(body: dict, s: DbSession, actor: Actor, request: Request):
        days = _parse_days(body)
        row = _load(s)
        old = _days(row.value)
        row.value = days
        row.updated_at = datetime.now(UTC)
        row.updated_by = actor
        out = _out(row)
        write_audit(
            s, actor=actor, action="settings.retention.update", target_type="settings",
            target_id=KEY, source_ip=_client_ip(request),
            summary={"from": old, "to": days},
        )
        s.commit()
        return out


def _load(s: Session) -> Setting:
    stmt = select(Setting).where(Setting.key == KEY).with_for_update()
    row = s.scalars(stmt).first()
    if row is None:
        row = Setting(key=KEY, value=14, updated_at=datetime.now(UTC), updated_by="system")
        s.add(row)
        s.flush()
    return row


def _days(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ApiError(500, "保留天數設定損毀", {"field": "retention_days"})
    return value


def _out(row: Setting) -> dict:
    return {
        "retention_days": _days(row.value),
        "min": MIN_DAYS,
        "max": MAX_DAYS,
        "updated_at": iso(row.updated_at),
        "updated_by": row.updated_by,
    }


def _parse_days(body: object) -> int:
    if not isinstance(body, dict):
        raise ApiError(400, "參數錯誤")
    unknown = set(body) - {"retention_days"}
    if unknown:
        raise ApiError(400, "未知的欄位", {"field": sorted(unknown)[0]})
    if "retention_days" not in body:
        raise ApiError(400, _RANGE_MSG, {"field": "retention_days"})
    value = body["retention_days"]
    if isinstance(value, bool) or not isinstance(value, int) or not MIN_DAYS <= value <= MAX_DAYS:
        raise ApiError(400, _RANGE_MSG, {"field": "retention_days"})
    return value


def _client_ip(request: Request) -> str | None:
    host = request.client.host if request.client else None
    if not host:
        return None
    try:
        return str(ip_address(host))
    except ValueError:
        return None
