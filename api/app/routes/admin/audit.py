"""GET /api/admin/audit-logs（TK-33，Spec 7.2）。

掛在 admin router 上，沿用 require_actor。只查詢，不寫入。
"""

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from api.app.audit import ACTIONS
from api.app.db import DbSession
from api.app.errors import ApiError
from api.app.models import AuditLog
from api.app.timefmt import iso

_MAX_PAGE_SIZE = 200


def _parse_time(name: str, raw: str | None) -> datetime | None:
    if raw is None or raw == "":
        return None
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        raise ApiError(400, f"{name} 必須是 ISO 8601 時間", {"field": name}) from None
    if dt.tzinfo is None:
        raise ApiError(400, f"{name} 必須帶時區（例如 Z）", {"field": name})
    return dt.astimezone(UTC)


def _ip(value: object) -> str | None:
    if value is None:
        return None
    text = str(value)
    slash = text.find("/")
    return text if slash < 0 else text[:slash]


def list_audit_logs(
    s: Session,
    from_: str | None,
    to: str | None,
    action: str | None,
    page: int,
    page_size: int,
) -> dict:
    if page < 1:
        raise ApiError(400, "page 必須是正整數", {"field": "page"})
    if page_size < 1 or page_size > _MAX_PAGE_SIZE:
        raise ApiError(400, "page_size 必須介於 1 到 200", {"field": "page_size"})
    if action is not None and action not in ACTIONS:
        raise ApiError(400, "未知的 action", {"field": "action"})

    t_from = _parse_time("from", from_)
    t_to = _parse_time("to", to)
    if t_from is not None and t_to is not None and t_from > t_to:
        raise ApiError(400, "from 必須早於或等於 to", {"field": "from"})

    conds = []
    if action is not None:
        conds.append(AuditLog.action == action)
    if t_from is not None:
        conds.append(AuditLog.occurred_at >= t_from)
    if t_to is not None:
        conds.append(AuditLog.occurred_at <= t_to)

    total = s.scalar(select(func.count()).select_from(AuditLog).where(*conds)) or 0
    rows = s.scalars(
        select(AuditLog)
        .where(*conds)
        .order_by(AuditLog.occurred_at.desc(), AuditLog.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return {
        "items": [_item(row) for row in rows],
        "page": page,
        "page_size": page_size,
        "total": total,
    }


def _item(row: AuditLog) -> dict:
    return {
        "id": row.id,
        "occurred_at": iso(row.occurred_at),
        "actor": row.actor,
        "action": row.action,
        "target_type": row.target_type,
        "target_id": row.target_id,
        "summary": row.summary,
        "source_ip": _ip(row.source_ip),
    }


def mount(router: APIRouter) -> None:
    """把查詢端點掛到已套用 require_actor 的 admin router。"""

    @router.get("/audit-logs")
    def get_audit_logs(
        s: DbSession,
        from_: Annotated[str | None, Query(alias="from")] = None,
        to: str | None = None,
        action: str | None = None,
        page: int = 1,
        page_size: int = 50,
    ):
        return list_audit_logs(s, from_, to, action, page, page_size)
