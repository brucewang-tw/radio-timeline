"""掃描時補齊尚未建檔的頻道（TK-44）。

成功解析之後、寫入 recording 之前呼叫。已存在的頻道不改 name、frequency、
sort_order、is_active。新建的頻道立刻 commit，後面的音訊失敗回滾不會把它清掉。
"""

from __future__ import annotations

from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from api.app.audit import write_audit
from api.app.models import Channel
from worker.importer.parser import ParsedFile
from worker.importer.scanner import ChannelInfo

_NAME_MAX = 100


def ensure_channel(session: Session, parsed: ParsedFile) -> ChannelInfo:
    row = _get(session, parsed.channel_key)
    if row is not None:
        return _info(row)
    try:
        with session.begin_nested():
            row = Channel(
                channel_key=parsed.channel_key,
                name=_name(parsed),
                frequency_mhz=_frequency(parsed),
                description=None,
                sort_order=_next_sort(session),
                is_active=True,
            )
            session.add(row)
            session.flush()
            write_audit(
                session,
                actor="system",
                action="channel.create",
                target_type="channel",
                target_id=str(row.id),
                summary={"before": None, "after": _audit_view(row)},
            )
        session.commit()
    except IntegrityError:
        row = _get(session, parsed.channel_key)
        if row is None:
            raise
    return _info(row)


def _get(session: Session, key: str) -> Channel | None:
    return session.execute(select(Channel).where(Channel.channel_key == key)).scalar_one_or_none()


def _name(parsed: ParsedFile) -> str:
    if parsed.source_type == "airband":
        raw = (parsed.template or "").strip() or parsed.channel_key
    else:
        raw = parsed.channel_key
    return raw[:_NAME_MAX]


def _frequency(parsed: ParsedFile) -> Decimal | None:
    if parsed.source_type != "airband":
        return None
    return parsed.frequency_mhz


def _next_sort(session: Session) -> int:
    current = session.scalar(select(func.max(Channel.sort_order)))
    return (0 if current is None else int(current)) + 1


def _info(row: Channel) -> ChannelInfo:
    return ChannelInfo(row.id, row.channel_key, row.is_active)


def _audit_view(row: Channel) -> dict:
    freq = row.frequency_mhz
    return {
        "channel_key": row.channel_key,
        "name": row.name,
        "frequency_mhz": None if freq is None else float(freq),
        "description": row.description,
        "sort_order": row.sort_order,
        "is_active": row.is_active,
    }
