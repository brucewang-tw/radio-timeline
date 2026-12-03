"""公開 API：GET/HEAD /api/recordings/{id}/audio（TK-18，Spec 7.1）。

- 200（全檔）／206（單一 Range），audio/mpeg、Content-Disposition: inline、Accept-Ranges: bytes。
- Range 不合法或超出 → 416（Content-Range: bytes */size）；多重 Range 不支援 → 416。
- 不存在 → 404；audio_present=false → 410 AUDIO_EXPIRED（B 版僅預留，P-04）。
- 路徑只由 DB 的 storage_key 決定，並確認解析後仍在 STORAGE_ROOT 內（防路徑穿越）。
- 解析後若落在 EVAL_ROOT（CER 樣本集）裡，同樣 404。樣本不經這個 API 送出。
"""

import logging
import re
import uuid
from collections.abc import Iterator
from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import Response, StreamingResponse
from sqlalchemy import select

from api.app.config import storage_root
from api.app.db import DbSession
from api.app.errors import ApiError
from api.app.models import Channel, Recording
from worker.eval.paths import eval_root, is_within

router = APIRouter(prefix="/api")
log = logging.getLogger("radio.api")
CHUNK = 64 * 1024
_RANGE = re.compile(r"^bytes=(\d*)-(\d*)$")


def _resolve(storage_key: str) -> Path | None:
    root = Path(storage_root()).resolve()
    p = (root / storage_key).resolve()
    if p != root and root not in p.parents:
        return None
    if is_within(p, eval_root()):
        return None
    return p


def _parse_range(header: str, size: int) -> tuple[int, int]:
    """回傳 (start, end) 含端點；不合法丟 ApiError 416。"""
    m = _RANGE.match(header.strip())
    bad = ApiError(416, "Range 不合法", headers={"Content-Range": f"bytes */{size}"})
    if not m or (m.group(1) == "" and m.group(2) == ""):
        raise bad
    a, b = m.group(1), m.group(2)
    if a == "":  # suffix: 最後 N bytes
        n = int(b)
        if n == 0 or size == 0:
            raise bad
        return max(size - n, 0), size - 1
    start = int(a)
    end = int(b) if b else size - 1
    if start >= size or end < start:
        raise bad
    return start, min(end, size - 1)


def _iter(path: Path, start: int, length: int) -> Iterator[bytes]:
    with path.open("rb") as f:
        f.seek(start)
        left = length
        while left > 0:
            buf = f.read(min(CHUNK, left))
            if not buf:
                break
            left -= len(buf)
            yield buf


@router.api_route("/recordings/{recording_id}/audio", methods=["GET", "HEAD"])
def get_audio(recording_id: str, request: Request, s: DbSession):
    try:
        rid = uuid.UUID(recording_id)
    except ValueError:
        raise ApiError(404, "錄音不存在") from None
    r = s.scalars(select(Recording).join(Channel, Channel.id == Recording.channel_id)
                  .where(Recording.id == rid, Channel.is_active.is_(True))).first()
    if r is None:
        raise ApiError(404, "錄音不存在")
    if not r.audio_present:
        raise ApiError(410, "音訊已清除")
    path = _resolve(r.storage_key)
    if path is None or not path.is_file():
        log.warning("audio file missing or outside storage root: recording=%s", r.id)
        raise ApiError(404, "錄音不存在")
    size = path.stat().st_size
    headers = {"Accept-Ranges": "bytes", "Content-Disposition": "inline",
               "Cache-Control": "public, max-age=3600"}
    rng = request.headers.get("range")
    if rng is None:
        start, end, status = 0, size - 1, 200
    else:
        start, end = _parse_range(rng, size)
        status = 206
        headers["Content-Range"] = f"bytes {start}-{end}/{size}"
    length = end - start + 1 if size else 0
    headers["Content-Length"] = str(length)
    if request.method == "HEAD":
        return Response(status_code=status, headers=headers, media_type="audio/mpeg")
    return StreamingResponse(_iter(path, start, length), status_code=status, headers=headers,
                             media_type="audio/mpeg")
