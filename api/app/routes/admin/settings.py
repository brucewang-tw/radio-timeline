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
from api.app.capacity import estimate
from api.app.config import storage_root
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
            return _public(s, 14, None, None)
        return _out(s, row)

    @router.put("/settings/retention")
    def put_retention(body: dict, s: DbSession, actor: Actor, request: Request):
        days = _parse_days(body)
        row = _load(s)
        old = _days(row.value)
        row.value = days
        row.updated_at = datetime.now(UTC)
        row.updated_by = actor
        out = _out(s, row)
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


def _out(session: Session, row: Setting) -> dict:
    return _public(session, _days(row.value), iso(row.updated_at), row.updated_by)


def _public(session: Session, days: int, updated_at: str | None, updated_by: str | None) -> dict:
    report = estimate(session, storage_root(), retention_days=days)
    return {
        "retention_days": days,
        "min": MIN_DAYS,
        "max": MAX_DAYS,
        "updated_at": updated_at,
        "updated_by": updated_by,
        "capacity_estimate": _estimate_fields(report),
    }


def _estimate_fields(report: dict) -> dict:
    return {
        "sample_sufficient": report["sample_sufficient"],
        "daily_mb": report["daily_mb"],
        "estimated_total_mb": report["estimated_total_mb"],
        "current_audio_bytes": report["current_audio_bytes"],
        "disk_total_bytes": report["disk_total_bytes"],
        "disk_used_bytes": report["disk_used_bytes"],
        "projected_disk_used_pct": report["projected_disk_used_pct"],
        "over_threshold": report["over_threshold"],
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
