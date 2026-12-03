"""目錄掃描與檔案過濾（Spec 6.2 步驟 1–6）。

只讀原始檔案：不得改名、刪除或移動。不計算 hash、不排程。
db_channel_lookup 會為尚未建檔的 channel_key 建立頻道（TK-44）。
產物 ScanResult 交給 TK-08（去重與時間衝突判斷）。
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from api.app.models import Recording
from worker.eval.paths import eval_root, is_within
from worker.importer.parser import ParsedFile, ParseError, parse, parse_under_root

UNKNOWN_CHANNEL = "UNKNOWN_CHANNEL"
CHANNEL_INACTIVE = "CHANNEL_INACTIVE"
IO_ERROR = "IO_ERROR"
EVAL_SAMPLE = "EVAL_SAMPLE"
MIN_AGE_SECONDS = 60


@dataclass(frozen=True)
class ChannelInfo:
    id: object
    channel_key: str
    is_active: bool


@dataclass(frozen=True)
class Candidate:
    path: str
    file_size: int
    file_mtime: datetime  # tz-aware UTC
    channel_id: object
    channel_key: str
    started_at: datetime
    source_type: str
    warnings: tuple[str, ...] = ()
    template: str | None = None
    frequency_mhz: Decimal | None = None


@dataclass(frozen=True)
class ImportError_:
    path: str
    reason: str
    message: str = ""

    def as_dict(self) -> dict:
        return {"path": self.path, "reason": self.reason, "message": self.message}


@dataclass
class ScanResult:
    candidates: list[Candidate] = field(default_factory=list)
    errors: list[ImportError_] = field(default_factory=list)  # 含 DIR_DATE_MISMATCH 警告
    files_seen: int = 0
    skipped_known: list[str] = field(default_factory=list)
    skipped_too_new: list[str] = field(default_factory=list)

    def add_error(self, path: str, reason: str, message: str = "") -> None:
        # 同一路徑同一 reason 每輪只記一筆
        if any(e.path == path and e.reason == reason for e in self.errors):
            return
        self.errors.append(ImportError_(path, reason, message))


KnownSource = Callable[[str, int, datetime], bool]
ChannelLookup = Callable[[ParsedFile], ChannelInfo | None]


def iter_mp3(roots: Iterable[str | Path]) -> Iterable[Path]:
    """遞迴列出 *.mp3（副檔名不分大小寫）；.tmp/.part/其他副檔名靜默忽略。"""
    for root in roots:
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames.sort()
            for name in sorted(filenames):
                if name.lower().endswith(".mp3"):
                    yield Path(dirpath) / name


def scan(
    roots: Iterable[str | Path],
    *,
    known_source: KnownSource,
    channel_lookup: ChannelLookup,
    now: float | None = None,
    source_type: str | None = None,
    import_timezone: str = "UTC",
) -> ScanResult:
    now = time.time() if now is None else now
    res = ScanResult()
    blocked = eval_root()
    for root in roots:
        for p in iter_mp3([root]):
            path = str(p)
            res.files_seen += 1
            if is_within(p, blocked):
                res.add_error(path, EVAL_SAMPLE, "樣本集不匯入")
                continue
            try:
                st = p.stat()
            except OSError as exc:
                res.add_error(path, IO_ERROR, str(exc))
                continue
            if now - st.st_mtime < MIN_AGE_SECONDS:
                res.skipped_too_new.append(path)
                continue
            mtime = datetime.fromtimestamp(st.st_mtime, tz=UTC)
            if known_source(path, st.st_size, mtime):
                res.skipped_known.append(path)
                continue
            if source_type:
                parsed = parse(path, source_type, import_timezone=import_timezone)
            else:
                parsed = parse_under_root(path, root, import_timezone=import_timezone)
            if isinstance(parsed, ParseError):
                res.add_error(path, parsed.reason, parsed.message)
                continue
            assert isinstance(parsed, ParsedFile)
            for w in parsed.warnings:
                res.add_error(path, w, "directory date differs from filename; filename wins")
            ch = channel_lookup(parsed)
            if ch is None:
                res.add_error(path, UNKNOWN_CHANNEL, f"channel_key={parsed.channel_key}")
                continue
            if not ch.is_active:
                res.add_error(path, CHANNEL_INACTIVE, f"channel_key={parsed.channel_key}")
                continue
            res.candidates.append(
                Candidate(path, st.st_size, mtime, ch.id, ch.channel_key, parsed.started_at,
                          parsed.source_type, parsed.warnings, parsed.template,
                          parsed.frequency_mhz)
            )
    return res


# --- DB adapter ---------------------------------------------------

def db_known_source(session: Session) -> KnownSource:
    def _known(path: str, size: int, mtime: datetime) -> bool:
        q = select(Recording.id).where(
            Recording.source_path == path,
            Recording.file_size == size,
            Recording.file_mtime == mtime,
        )
        return session.execute(q.limit(1)).first() is not None

    return _known


def db_channel_lookup(session: Session) -> ChannelLookup:
    """沒有這支頻道就建立。同一輪同一個 key 只查一次。"""
    from worker.importer.channels import ensure_channel

    cache: dict[str, ChannelInfo] = {}

    def _lookup(parsed: ParsedFile) -> ChannelInfo:
        info = cache.get(parsed.channel_key)
        if info is None:
            info = ensure_channel(session, parsed)
            cache[parsed.channel_key] = info
        return info

    return _lookup
