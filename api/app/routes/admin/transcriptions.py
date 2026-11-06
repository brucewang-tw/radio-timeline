"""管理端轉錄重試與改字（TK-35，Spec 5.2／7.2、SDD 6.2／6.5）。

成功的操作在同一筆交易寫 audit，然後 commit。
retry 的 summary 只記 status 與 retry_count。改字只記目標 id，不存全文、不留歷程。
"""

import uuid
from datetime import UTC, datetime
from ipaddress import ip_address

from fastapi import APIRouter, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from api.app.actor import Actor
from api.app.audit import write_audit
from api.app.db import DbSession
from api.app.errors import ApiError
from api.app.manual_retry import reset_for_manual_retry
from api.app.models import Transcription, TranscriptionSegment
from api.app.timefmt import iso

_LOCKED = ("start_ms", "end_ms", "sequence")


def mount(router: APIRouter) -> None:
    """掛到已套用 require_actor 的 admin router。"""

    @router.post("/transcriptions/{transcription_id}/retry", status_code=202)
    def retry_transcription(transcription_id: str, s: DbSession, actor: Actor, request: Request):
        t = _get_transcription(s, transcription_id)
        if t.status == "processing":
            raise ApiError(409, "轉錄處理中，不可重試", {"field": "status"})
        before = {"status": t.status, "retry_count": t.retry_count}
        reset_for_manual_retry(t)
        out = {"id": str(t.id), "status": t.status, "retry_count": t.retry_count}
        write_audit(
            s, actor=actor, action="transcription.retry", target_type="transcription",
            target_id=str(t.id), source_ip=_client_ip(request),
            summary={"before": before, "after": {"status": "pending", "retry_count": 0}},
        )
        s.commit()
        return out

    @router.patch("/transcriptions/{transcription_id}")
    def patch_transcription(transcription_id: str, body: dict, s: DbSession, actor: Actor,
                            request: Request):
        t = _get_transcription(s, transcription_id)
        if _has_segments(s, t.id):
            raise ApiError(409, "已有句子，請改用 segment 端點", {"field": "full_text"})
        t.full_text = _parse_full_text(body)
        t.edited_at = datetime.now(UTC)
        out = _transcription_out(t)
        write_audit(
            s, actor=actor, action="transcription.edit", target_type="transcription",
            target_id=str(t.id), source_ip=_client_ip(request),
            summary={"transcription_id": str(t.id)},
        )
        s.commit()
        return out

    @router.patch("/segments/{segment_id}")
    def patch_segment(segment_id: str, body: dict, s: DbSession, actor: Actor, request: Request):
        seg = _get_segment(s, segment_id)
        seg.text = _parse_segment_text(body)
        t = _get_transcription(s, str(seg.transcription_id))
        rows = s.scalars(
            select(TranscriptionSegment)
            .where(TranscriptionSegment.transcription_id == t.id)
            .order_by(TranscriptionSegment.sequence)
        ).all()
        t.full_text = "\n".join(row.text for row in rows)
        t.edited_at = datetime.now(UTC)
        out = _segment_out(seg)
        write_audit(
            s, actor=actor, action="transcription.edit", target_type="transcription",
            target_id=str(t.id), source_ip=_client_ip(request),
            summary={"transcription_id": str(t.id), "segment_id": str(seg.id)},
        )
        s.commit()
        return out


def _transcription_out(t: Transcription) -> dict:
    return {
        "id": str(t.id),
        "recording_id": str(t.recording_id),
        "status": t.status,
        "full_text": t.full_text,
        "edited_at": iso(t.edited_at),
    }


def _segment_out(seg: TranscriptionSegment) -> dict:
    return {
        "id": str(seg.id),
        "sequence": seg.sequence,
        "start_ms": seg.start_ms,
        "end_ms": seg.end_ms,
        "text": seg.text,
    }


def _get_transcription(s: Session, raw: str) -> Transcription:
    try:
        key = uuid.UUID(raw)
    except ValueError:
        raise ApiError(404, "逐字稿不存在") from None
    t = s.get(Transcription, key, with_for_update=True)
    if t is None:
        raise ApiError(404, "逐字稿不存在")
    return t


def _get_segment(s: Session, raw: str) -> TranscriptionSegment:
    try:
        key = uuid.UUID(raw)
    except ValueError:
        raise ApiError(404, "句子不存在") from None
    seg = s.get(TranscriptionSegment, key, with_for_update=True)
    if seg is None:
        raise ApiError(404, "句子不存在")
    return seg


def _has_segments(s: Session, transcription_id: uuid.UUID) -> bool:
    q = (select(TranscriptionSegment.id)
         .where(TranscriptionSegment.transcription_id == transcription_id)
         .limit(1))
    return s.scalar(q) is not None


def _parse_segment_text(body: object) -> str:
    if not isinstance(body, dict):
        raise ApiError(400, "參數錯誤")
    locked = [name for name in _LOCKED if name in body]
    if locked:
        raise ApiError(400, "時間戳不可修改", {"field": locked[0]})
    unknown = set(body) - {"text"}
    if unknown:
        raise ApiError(400, "未知的欄位", {"field": sorted(unknown)[0]})
    if "text" not in body:
        raise ApiError(400, "text 為必填", {"field": "text"})
    value = body["text"]
    if not isinstance(value, str) or value.strip() == "":
        raise ApiError(400, "text 不可為空", {"field": "text"})
    return value


def _parse_full_text(body: object) -> str:
    if not isinstance(body, dict):
        raise ApiError(400, "參數錯誤")
    unknown = set(body) - {"full_text"}
    if unknown:
        raise ApiError(400, "未知的欄位", {"field": sorted(unknown)[0]})
    if "full_text" not in body or not isinstance(body["full_text"], str):
        raise ApiError(400, "full_text 必須是字串", {"field": "full_text"})
    return body["full_text"]


def _client_ip(request: Request) -> str | None:
    host = request.client.host if request.client else None
    if not host:
        return None
    try:
        return str(ip_address(host))
    except ValueError:
        return None
