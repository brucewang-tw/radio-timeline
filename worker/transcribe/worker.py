"""轉錄 worker 與狀態機（TK-13，Spec 5.1／5.2／8／9）。

pending → processing → completed（completed 即自動公開，F-007）。
- 每 10 秒輪詢（scheduler），每輪最多認領 `concurrency` 筆（FOR UPDATE SKIP LOCKED）。
- 成功：寫 full_text、segments、engine、language、completed_at；recording → ready。
- 空白結果：completed、full_text=""、無 segments。
- 音訊無法讀取（檔案不存在或 ffprobe 失敗）：recording → error；transcription → failed
  （不可轉錄，重試無意義）。
- 引擎失敗或逾時：`on_failure` 自動重試（TK-14，見 retry.py）。
"""

from __future__ import annotations

import logging
import os
import time
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import delete, select, update
from sqlalchemy.orm import sessionmaker

from api.app.models import Recording, Transcription, TranscriptionSegment
from api.app.queries import public_transcriptions  # noqa: F401  (re-export)
from worker.importer.ingest import InvalidAudio, probe_duration_ms
from worker.transcribe.engine import TranscriptionEngine
from worker.transcribe.retry import (
    TranscriptionTimeout,
    call_with_timeout,
    next_state,
    timeout_seconds,
)
from worker.transcribe.segmenter import segment

log = logging.getLogger("radio_timeline.transcribe")

AUDIO_UNREADABLE = "AUDIO_UNREADABLE"


def utcnow() -> datetime:
    return datetime.now(UTC)


@dataclass
class Outcome:
    transcription_id: uuid.UUID
    status: str
    error: str | None = None


class AudioUnreadable(Exception):
    pass


def _err_text(exc: BaseException) -> str:
    return f"{type(exc).__name__}: {exc}"[:2000]


class TranscriptionWorker:
    def __init__(self, factory: sessionmaker, engine: TranscriptionEngine, storage_root: str,
                 concurrency: int = 1, now: Callable[[], datetime] = utcnow,
                 probe: Callable[[str], int] = probe_duration_ms):
        self.factory = factory
        self.engine = engine
        self.storage_root = Path(storage_root)
        self.concurrency = max(1, int(concurrency))
        self.now = now
        self.probe = probe
        self.timeout_fn = timeout_seconds
        self._stuck: list = []  # 逾時後仍在跑的引擎執行緒

    # ---- retry_wait 到期 ------------------------------------------------
    def promote_due(self) -> int:
        """retry_wait 且 next_retry_at <= now → pending。"""
        with self.factory.begin() as s:
            res = s.execute(update(Transcription).where(
                Transcription.status == "retry_wait",
                Transcription.next_retry_at <= self.now()).values(status="pending"))
            return res.rowcount or 0

    # ---- 認領 ----------------------------------------------------------
    def claim(self, limit: int) -> list[uuid.UUID]:
        """pending → processing（原子認領，多 worker 安全）。"""
        with self.factory.begin() as s:
            ids = list(s.scalars(
                select(Transcription.id)
                .where(Transcription.status == "pending")
                .order_by(Transcription.created_at)
                .limit(limit)
                .with_for_update(skip_locked=True)))
            if ids:
                s.execute(update(Transcription).where(Transcription.id.in_(ids))
                          .values(status="processing"))
        return ids

    def tick(self) -> list[Outcome]:
        """一輪：retry_wait 到期轉 pending → 認領並處理，回傳每筆結果。"""
        self.promote_due()
        self._stuck = [t for t in self._stuck if t.is_alive()]
        free = self.concurrency - len(self._stuck)  # 逾時仍在跑的引擎佔用並行額度
        if free <= 0:
            return []
        ids = self.claim(free)
        if not ids:
            return []
        if len(ids) == 1:
            return [self.process(ids[0])]
        with ThreadPoolExecutor(max_workers=len(ids)) as ex:
            return list(ex.map(self.process, ids))

    # ---- 處理一筆 ------------------------------------------------------
    def _load(self, tid: uuid.UUID) -> tuple[uuid.UUID, str, int]:
        with self.factory() as s:
            t = s.get(Transcription, tid)
            r = s.get(Recording, t.recording_id)
            return r.id, r.storage_key, r.duration_ms

    def audio_path(self, storage_key: str) -> str:
        return str(self.storage_root / storage_key)

    def check_audio(self, path: str) -> int:
        if not os.path.isfile(path) or not os.access(path, os.R_OK):
            raise AudioUnreadable(f"audio file missing or unreadable: {path}")
        try:
            return self.probe(path)
        except InvalidAudio as e:
            raise AudioUnreadable(str(e)) from e

    def run_engine(self, path: str, duration_ms: int):
        try:
            return call_with_timeout(lambda: self.engine.transcribe(path),
                                     self.timeout_fn(duration_ms))
        except TranscriptionTimeout as e:
            self._stuck.append(e.thread)
            raise

    def process(self, tid: uuid.UUID) -> Outcome:
        rid, key, duration_ms = self._load(tid)
        path = self.audio_path(key)
        try:
            self.check_audio(path)
        except AudioUnreadable as e:
            self._mark_unreadable(tid, rid, _err_text(e))
            return Outcome(tid, "failed", AUDIO_UNREADABLE)
        try:
            started = time.monotonic()
            raw = self.run_engine(path, duration_ms)
            processing_ms = max(0, int(round((time.monotonic() - started) * 1000)))
            result = segment(raw, duration_ms)
        except Exception as e:  # noqa: BLE001 — 引擎任何失敗都進失敗流程
            log.warning("transcription %s failed: %s", tid, e)
            return self.on_failure(tid, _err_text(e))
        self._complete(tid, rid, raw, result, processing_ms)
        return Outcome(tid, "completed")

    # ---- 狀態寫入 -------------------------------------------------------
    def _complete(self, tid, rid, raw, result, processing_ms: int) -> None:
        with self.factory.begin() as s:
            s.execute(delete(TranscriptionSegment)
                      .where(TranscriptionSegment.transcription_id == tid))
            s.add_all([TranscriptionSegment(transcription_id=tid, sequence=x.sequence,
                                            start_ms=x.start_ms, end_ms=x.end_ms, text=x.text)
                       for x in result.sentences])
            s.execute(update(Transcription).where(Transcription.id == tid).values(
                status="completed", full_text=result.full_text, engine=raw.engine,
                language=(raw.language or None) and raw.language[:8],
                completed_at=self.now(), next_retry_at=None, last_error=None,
                processing_ms=processing_ms))
            s.execute(update(Recording).where(Recording.id == rid).values(status="ready"))

    def _mark_unreadable(self, tid, rid, err: str) -> None:
        with self.factory.begin() as s:
            s.execute(update(Transcription).where(Transcription.id == tid).values(
                status="failed", last_error=f"{AUDIO_UNREADABLE}: {err}", next_retry_at=None))
            s.execute(update(Recording).where(Recording.id == rid).values(status="error"))

    def on_failure(self, tid: uuid.UUID, err: str) -> Outcome:
        """retry_count+1、記 last_error；<3 → retry_wait（1／5 分鐘），達 3 → failed。"""
        with self.factory.begin() as s:
            t = s.get(Transcription, tid, with_for_update=True)
            count = t.retry_count + 1
            status, nxt = next_state(count, self.now())
            t.retry_count, t.status, t.next_retry_at, t.last_error = count, status, nxt, err
        return Outcome(tid, status, err)

    def recover_stale(self) -> int:
        """worker 啟動時：上次程序中斷留下的 processing 改回 pending。"""
        with self.factory.begin() as s:
            res = s.execute(update(Transcription).where(Transcription.status == "processing")
                            .values(status="pending"))
            return res.rowcount or 0
