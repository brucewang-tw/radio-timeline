"""音訊驗證、複製儲存、寫入 recording（Spec 6.2 步驟 9–11，TK-09）。

輸入 TK-08 的 Decision（kind="new"），產物 import_one(...) 交給 TK-10。
原始檔只讀：不改名、不刪除、不修改（Q-15）。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import uuid
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from api.app.models import Recording, Transcription
from worker.eval.paths import eval_root, is_within
from worker.importer.dedupe import Decision

INVALID_AUDIO = "INVALID_AUDIO"
IO_ERROR = "IO_ERROR"
EVAL_SAMPLE = "EVAL_SAMPLE"
TAIPEI = ZoneInfo("Asia/Taipei")
FFPROBE = os.environ.get("FFPROBE_PATH", "ffprobe")
FFPROBE_TIMEOUT = 60


class InvalidAudio(Exception):
    pass


@dataclass(frozen=True)
class IngestResult:
    kind: Literal["imported", "error"]
    path: str
    recording_id: uuid.UUID | None = None
    reason: str | None = None
    message: str = ""


def probe_duration_ms(path: str) -> int:
    """ffprobe 取 duration（ms）；失敗、無音訊串流或為 0 → InvalidAudio。"""
    try:
        out = subprocess.run(
            [FFPROBE, "-v", "error", "-select_streams", "a:0",
             "-show_entries", "format=duration:stream=codec_type", "-of", "json", path],
            capture_output=True, text=True, timeout=FFPROBE_TIMEOUT, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise InvalidAudio(f"ffprobe failed: {exc}") from exc
    if out.returncode != 0:
        raise InvalidAudio(out.stderr.strip()[:300] or f"ffprobe rc={out.returncode}")
    try:
        info = json.loads(out.stdout or "{}")
        if not info.get("streams"):
            raise InvalidAudio("no audio stream")
        dur = float(info["format"]["duration"])
    except (ValueError, KeyError, TypeError) as exc:
        raise InvalidAudio(f"no duration: {exc}") from exc
    ms = int(round(dur * 1000))
    if ms <= 0:
        raise InvalidAudio("duration is 0")
    return ms


def storage_key_for(channel_id, started_at, recording_id) -> str:
    local = started_at.astimezone(TAIPEI)
    return f"{channel_id}/{local:%Y/%m/%d}/{recording_id}.mp3"


def import_one(session: Session, decision: Decision, storage_root: str | Path,
               import_job_id: uuid.UUID | None = None) -> IngestResult:
    """匯入單一新檔。成功時在 savepoint 內寫 recording+transcription（呼叫端 commit）。"""
    assert decision.kind == "new" and decision.content_hash
    c = decision.candidate
    if is_within(Path(c.path), eval_root()):
        return IngestResult("error", c.path, reason=EVAL_SAMPLE, message="樣本集不匯入")
    try:
        duration_ms = probe_duration_ms(c.path)
    except InvalidAudio as exc:
        return IngestResult("error", c.path, reason=INVALID_AUDIO, message=str(exc))

    rid = uuid.uuid4()
    key = storage_key_for(c.channel_id, c.started_at, rid)
    dest = Path(storage_root) / key
    tmp = dest.with_suffix(".mp3.part")
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(c.path, tmp)  # 原檔只讀
        os.replace(tmp, dest)
    except OSError as exc:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        return IngestResult("error", c.path, reason=IO_ERROR, message=str(exc))

    try:
        with session.begin_nested():  # 同一交易寫 recording + transcription
            session.add(Recording(
                id=rid, channel_id=c.channel_id, source_type=c.source_type,
                source_path=c.path, file_size=c.file_size, file_mtime=c.file_mtime,
                content_hash=decision.content_hash, storage_key=key,
                started_at=c.started_at,
                ended_at=c.started_at + timedelta(milliseconds=duration_ms),
                duration_ms=duration_ms, status="imported", import_job_id=import_job_id,
            ))
            session.flush()
            session.add(Transcription(recording_id=rid, status="pending"))
            session.flush()
    except Exception:
        dest.unlink(missing_ok=True)  # DB 失敗時不留孤兒檔
        raise
    return IngestResult("imported", c.path, recording_id=rid)
