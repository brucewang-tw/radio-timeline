"""管理端告警列表與測試通知（TK-56）。"""

from fastapi import APIRouter, Request
from sqlalchemy import func, select

from api.app.actor import Actor
from api.app.alerts import load_channels, send_test
from api.app.audit import write_audit
from api.app.db import DbSession
from api.app.errors import ApiError
from api.app.models import AlertEvent
from api.app.timefmt import iso

_MAX_PAGE_SIZE = 200


def mount(router: APIRouter) -> None:
    @router.get("/alerts")
    def list_alerts(s: DbSession, status: str = "open", page: int = 1, page_size: int = 50):
        if status not in {"open", "all"}:
            raise ApiError(400, "status 必須是 open 或 all", {"field": "status"})
        if page < 1:
            raise ApiError(400, "page 必須是正整數", {"field": "page"})
        if page_size < 1 or page_size > _MAX_PAGE_SIZE:
            raise ApiError(400, "page_size 必須介於 1 到 200", {"field": "page_size"})
        query = select(AlertEvent)
        count_query = select(func.count()).select_from(AlertEvent)
        if status == "open":
            query = query.where(AlertEvent.resolved_at.is_(None))
            count_query = count_query.where(AlertEvent.resolved_at.is_(None))
        total = s.scalar(count_query) or 0
        rows = s.scalars(
            query.order_by(AlertEvent.first_at.desc(), AlertEvent.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
        return {
            "items": [_out(row) for row in rows],
            "page": page,
            "page_size": page_size,
            "total": total,
        }

    @router.post("/alerts/test", status_code=202)
    def test_alert(s: DbSession, actor: Actor, request: Request):
        results = send_test(load_channels())
        write_audit(
            s, actor=actor, action="alert.test", target_type="alert",
            source_ip=_client_ip(request),
            summary={
                "channels": [item["channel"] for item in results],
                "ok": [item["ok"] for item in results],
            },
        )
        s.commit()
        return {"results": results}


def _out(row: AlertEvent) -> dict:
    return {
        "id": row.id,
        "alert_key": row.alert_key,
        "level": row.level,
        "message": row.message,
        "first_at": iso(row.first_at),
        "last_sent_at": iso(row.last_sent_at),
        "resolved_at": iso(row.resolved_at),
    }


def _client_ip(request: Request) -> str | None:
    from ipaddress import ip_address

    raw = (request.client.host if request.client else "") or ""
    try:
        return str(ip_address(raw))
    except ValueError:
        return None
