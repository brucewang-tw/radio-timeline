"""管理端頻道 CRUD（TK-34，Spec 4.1／7.2）。

成功的新增、修改、刪除在同一筆交易寫 audit，然後 commit。
summary 只記變更欄位的前後值。有錄音的頻道不硬刪，回 409。
"""

import re
import uuid
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from ipaddress import ip_address

from fastapi import APIRouter, Request, Response
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from api.app.actor import Actor
from api.app.audit import write_audit
from api.app.db import DbSession
from api.app.errors import ApiError
from api.app.models import Channel, Recording
from api.app.timefmt import iso

_KEY = re.compile(r"^[a-z0-9]{1,32}$")
_FIELDS = ("channel_key", "name", "frequency_mhz", "description", "sort_order", "is_active")
_INT_MIN, _INT_MAX = -2147483648, 2147483647


def mount(router: APIRouter) -> None:
    """掛到已套用 require_actor 的 admin router。"""

    @router.get("/channels")
    def list_channels(s: DbSession):
        rows = s.scalars(select(Channel).order_by(Channel.sort_order, Channel.channel_key)).all()
        return {"items": [_out(c) for c in rows]}

    @router.post("/channels", status_code=201)
    def create_channel(body: dict, s: DbSession, actor: Actor, request: Request):
        data = _parse(body, partial=False)
        if _key_taken(s, data["channel_key"]):
            raise ApiError(409, "channel_key 已存在", {"field": "channel_key"})
        ch = Channel(**data)
        s.add(ch)
        s.flush()
        s.refresh(ch)
        out = _out(ch)
        write_audit(
            s, actor=actor, action="channel.create", target_type="channel",
            target_id=str(ch.id), source_ip=_client_ip(request),
            summary={"before": None, "after": _audit_view(ch)},
        )
        _commit(s)
        return out

    @router.get("/channels/{channel_id}")
    def get_channel(channel_id: str, s: DbSession):
        return _out(_get(s, channel_id))

    @router.patch("/channels/{channel_id}")
    def update_channel(channel_id: str, body: dict, s: DbSession, actor: Actor, request: Request):
        ch = _get(s, channel_id)
        data = _parse(body, partial=True)
        if "channel_key" in data and _key_taken(s, data["channel_key"], ch.id):
            raise ApiError(409, "channel_key 已存在", {"field": "channel_key"})
        before, after = _apply(ch, data)
        if not after:
            return _out(ch)
        s.flush()
        s.refresh(ch)
        out = _out(ch)
        write_audit(
            s, actor=actor, action="channel.update", target_type="channel",
            target_id=str(ch.id), source_ip=_client_ip(request),
            summary={"before": before, "after": after},
        )
        _commit(s)
        return out

    @router.delete("/channels/{channel_id}", status_code=204)
    def delete_channel(channel_id: str, s: DbSession, actor: Actor, request: Request):
        ch = _get(s, channel_id)
        n = s.scalar(
            select(func.count()).select_from(Recording).where(Recording.channel_id == ch.id)
        )
        if n:
            raise ApiError(409, "此頻道已有錄音，請改為停用", {"field": "id"})
        view, cid = _audit_view(ch), str(ch.id)
        s.delete(ch)
        write_audit(
            s, actor=actor, action="channel.delete", target_type="channel",
            target_id=cid, source_ip=_client_ip(request),
            summary={"before": view, "after": None},
        )
        _commit(s)
        return Response(status_code=204)


def _out(c: Channel) -> dict:
    return {
        "id": str(c.id),
        "channel_key": c.channel_key,
        "name": c.name,
        "frequency_mhz": _freq_out(c.frequency_mhz),
        "description": c.description,
        "sort_order": c.sort_order,
        "is_active": c.is_active,
        "created_at": iso(c.created_at),
        "updated_at": iso(c.updated_at),
    }


def _audit_view(c: Channel) -> dict:
    return {
        "channel_key": c.channel_key,
        "name": c.name,
        "frequency_mhz": _freq_out(c.frequency_mhz),
        "description": c.description,
        "sort_order": c.sort_order,
        "is_active": c.is_active,
    }


def _apply(ch: Channel, data: dict) -> tuple[dict, dict]:
    before, after = {}, {}
    for field, value in data.items():
        old = getattr(ch, field)
        if _same(field, old, value):
            continue
        before[field] = _jsonish(field, old)
        after[field] = _jsonish(field, value)
        setattr(ch, field, value)
    return before, after


def _same(field: str, old, new) -> bool:
    if field == "frequency_mhz":
        if old is None or new is None:
            return old is None and new is None
        return Decimal(old) == Decimal(new)
    return old == new


def _jsonish(field: str, value):
    if field == "frequency_mhz":
        return _freq_out(value)
    return value


def _get(s: Session, raw: str) -> Channel:
    try:
        cid = uuid.UUID(raw)
    except ValueError:
        raise ApiError(404, "頻道不存在") from None
    ch = s.get(Channel, cid)
    if ch is None:
        raise ApiError(404, "頻道不存在")
    return ch


def _key_taken(s: Session, key: str, except_id: uuid.UUID | None = None) -> bool:
    q = select(Channel.id).where(Channel.channel_key == key)
    if except_id is not None:
        q = q.where(Channel.id != except_id)
    return s.scalar(q.limit(1)) is not None


def _commit(s: Session) -> None:
    try:
        s.commit()
    except IntegrityError:
        s.rollback()
        raise ApiError(409, "channel_key 已存在", {"field": "channel_key"}) from None


def _parse(body: object, *, partial: bool) -> dict:
    if not isinstance(body, dict):
        raise ApiError(400, "參數錯誤")
    unknown = set(body) - set(_FIELDS)
    if unknown:
        raise ApiError(400, "未知的欄位", {"field": sorted(unknown)[0]})
    if not partial:
        for req in ("channel_key", "name"):
            if req not in body:
                raise ApiError(400, f"{req} 為必填", {"field": req})
    data: dict = {}
    if "channel_key" in body:
        data["channel_key"] = _key(body["channel_key"])
    if "name" in body:
        data["name"] = _name(body["name"])
    if "frequency_mhz" in body:
        data["frequency_mhz"] = _freq_in(body["frequency_mhz"])
    elif not partial:
        data["frequency_mhz"] = None
    if "description" in body:
        data["description"] = _description(body["description"])
    elif not partial:
        data["description"] = None
    if "sort_order" in body:
        data["sort_order"] = _sort(body["sort_order"])
    elif not partial:
        data["sort_order"] = 0
    if "is_active" in body:
        data["is_active"] = _active(body["is_active"])
    elif not partial:
        data["is_active"] = True
    return data


def _key(value: object) -> str:
    if not isinstance(value, str):
        raise ApiError(400, "channel_key 必須是 1–32 碼小寫英數", {"field": "channel_key"})
    key = value.strip().lower()
    if _KEY.fullmatch(key) is None:
        raise ApiError(400, "channel_key 必須是 1–32 碼小寫英數", {"field": "channel_key"})
    return key


def _name(value: object) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ApiError(400, "name 為必填", {"field": "name"})
    name = value.strip()
    if len(name) > 100:
        raise ApiError(400, "name 長度不可超過 100", {"field": "name"})
    return name


def _description(value: object) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ApiError(400, "description 必須是字串", {"field": "description"})
    return value


def _sort(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ApiError(400, "sort_order 必須是整數", {"field": "sort_order"})
    if not _INT_MIN <= value <= _INT_MAX:
        raise ApiError(400, "sort_order 超出範圍", {"field": "sort_order"})
    return value


def _active(value: object) -> bool:
    if not isinstance(value, bool):
        raise ApiError(400, "is_active 必須是布林值", {"field": "is_active"})
    return value


def _freq_in(value: object) -> Decimal | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ApiError(400, "frequency_mhz 必須是數字", {"field": "frequency_mhz"})
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        raise ApiError(400, "frequency_mhz 必須是數字", {"field": "frequency_mhz"}) from None
    if not number.is_finite():
        raise ApiError(400, "frequency_mhz 必須是數字", {"field": "frequency_mhz"})
    quantized = number.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
    if quantized.copy_abs() >= Decimal("100000"):
        raise ApiError(400, "frequency_mhz 超出範圍", {"field": "frequency_mhz"})
    return quantized


def _freq_out(value) -> float | None:
    return None if value is None else float(value)


def _client_ip(request: Request) -> str | None:
    host = request.client.host if request.client else None
    if not host:
        return None
    try:
        return str(ip_address(host))
    except ValueError:
        return None
