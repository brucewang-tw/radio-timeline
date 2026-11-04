"""公開 API：channels、recordings、transcription（TK-16／TK-17，Spec 7.1）。

只回傳 completed 的逐字稿內容（public_transcriptions()）；不回傳 source_path、storage_key、
last_error 等內部欄位。
"""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Query
from sqlalchemy import select

from api.app.db import DbSession
from api.app.errors import ApiError
from api.app.models import Channel, Recording, Transcription, TranscriptionSegment
from api.app.queries import public_transcriptions
from api.app.timefmt import iso

router = APIRouter(prefix="/api")
DEFAULT_WINDOW = timedelta(hours=6)
MAX_SPAN = timedelta(days=7)
PREVIEW_CHARS = 40


def _parse_time(name: str, raw: str | None) -> datetime | None:
    if raw is None or raw == "":
        return None
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00").replace(" ", "+"))
    except ValueError:
        raise ApiError(400, f"{name} 必須是 ISO 8601 時間", {"field": name}) from None
    if dt.tzinfo is None:
        raise ApiError(400, f"{name} 必須帶時區（例如 Z）", {"field": name})
    return dt.astimezone(UTC)


def _parse_uuid(raw: str) -> uuid.UUID | None:
    try:
        return uuid.UUID(raw)
    except ValueError:
        return None


def _freq(v):
    return float(v) if v is not None else None


@router.get("/channels")
def list_channels(s: DbSession):
    rows = s.scalars(select(Channel).where(Channel.is_active.is_(True))
                     .order_by(Channel.sort_order, Channel.channel_key)).all()
    return {"items": [{"id": str(c.id), "channel_key": c.channel_key, "name": c.name,
                       "frequency_mhz": _freq(c.frequency_mhz), "sort_order": c.sort_order}
                      for c in rows]}


@router.get("/recordings")
def list_recordings(
    s: DbSession,
    from_: Annotated[str | None, Query(alias="from")] = None,
    to: str | None = None,
    channel_ids: str | None = None,
):
    t_to = _parse_time("to", to)
    t_from = _parse_time("from", from_)
    if t_to is None:
        t_to = datetime.now(UTC).replace(microsecond=0)
    if t_from is None:
        t_from = t_to - DEFAULT_WINDOW
    if t_from >= t_to:
        raise ApiError(400, "from 必須早於 to", {"field": "from"})
    if t_to - t_from > MAX_SPAN:
        raise ApiError(400, "查詢跨度不可超過 7 天", {"field": "to"})

    ids: list[uuid.UUID] | None = None
    if channel_ids is not None:
        parts = [p.strip() for p in channel_ids.split(",") if p.strip()]
        ids = [_parse_uuid(p) for p in parts]
        if not ids or any(i is None for i in ids):
            raise ApiError(400, "channel_ids 必須是逗號分隔的 UUID", {"field": "channel_ids"})

    pub = public_transcriptions().subquery()
    q = (select(Recording, pub.c.full_text, pub.c.id.label("tid"))
         .join(Channel, Channel.id == Recording.channel_id)
         .outerjoin(pub, pub.c.recording_id == Recording.id)
         .where(Channel.is_active.is_(True),
                Recording.ended_at > t_from, Recording.started_at < t_to)
         .order_by(Recording.started_at, Recording.id))
    if ids is not None:
        q = q.where(Recording.channel_id.in_(ids))
    items = []
    for r, full_text, tid in s.execute(q).all():
        done = tid is not None
        items.append({"id": str(r.id), "channel_id": str(r.channel_id),
                      "started_at": iso(r.started_at), "ended_at": iso(r.ended_at),
                      "duration_ms": r.duration_ms, "audio_present": r.audio_present,
                      "has_transcription": done,
                      "preview": _preview(full_text) if done else None})
    return {"from": iso(t_from), "to": iso(t_to), "items": items}


def _preview(text: str | None) -> str | None:
    if not text:
        return None
    flat = " ".join(text.split())
    return flat if len(flat) <= PREVIEW_CHARS else flat[:PREVIEW_CHARS] + "…"


@router.get("/recordings/{recording_id}/transcription")
def get_transcription(recording_id: str, s: DbSession):
    rid = _parse_uuid(recording_id)
    t = None
    if rid is not None:
        t = s.scalars(public_transcriptions()
                      .join(Recording, Recording.id == Transcription.recording_id)
                      .join(Channel, Channel.id == Recording.channel_id)
                      .where(Transcription.recording_id == rid,
                             Channel.is_active.is_(True))).first()
    if t is None:
        raise ApiError(404, "逐字稿不存在或尚未完成")
    segs = s.scalars(select(TranscriptionSegment)
                     .where(TranscriptionSegment.transcription_id == t.id)
                     .order_by(TranscriptionSegment.sequence)).all()
    return {"recording_id": str(t.recording_id), "status": t.status,
            "full_text": t.full_text, "edited_at": iso(t.edited_at),
            "segments": [{"id": str(g.id), "sequence": g.sequence, "start_ms": g.start_ms,
                          "end_ms": g.end_ms, "text": g.text} for g in segs]}
