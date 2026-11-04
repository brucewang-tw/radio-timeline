"""檔名解析器（Spec 6.1／6.2 步驟 4–5）。純函式，不讀寫檔案系統或 DB。

parse(path, source_type="ymd_channel_time") -> ParsedFile | ParseError
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import PurePath
from zoneinfo import ZoneInfo

TAIPEI = ZoneInfo("Asia/Taipei")

BAD_FILENAME = "BAD_FILENAME"
INVALID_TIMESTAMP = "INVALID_TIMESTAMP"
DIR_DATE_MISMATCH = "DIR_DATE_MISMATCH"  # 警告：照常匯入（R-01）

FILENAME_RE = re.compile(r"^([A-Za-z0-9]{1,32})_(\d{8})_(\d{6})\.mp3$", re.IGNORECASE)


@dataclass(frozen=True)
class ParsedFile:
    path: str
    source_type: str
    channel_key: str  # 已轉小寫
    started_at: datetime  # tz-aware UTC
    warnings: tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class ParseError:
    path: str
    source_type: str
    reason: str
    message: str


ParseResult = ParsedFile | ParseError
Parser = Callable[[str], ParseResult]

_PARSERS: dict[str, Parser] = {}


def register(source_type: str) -> Callable[[Parser], Parser]:
    def deco(fn: Parser) -> Parser:
        _PARSERS[source_type] = fn
        return fn

    return deco


def parse(path: str | PurePath, source_type: str = "ymd_channel_time") -> ParseResult:
    try:
        fn = _PARSERS[source_type]
    except KeyError as exc:
        raise ValueError(f"unknown source_type: {source_type}") from exc
    return fn(str(path))


def _dir_date(p: PurePath) -> tuple[int, int, int] | None:
    parts = p.parent.parts
    if len(parts) < 3:
        return None
    y, m, d = parts[-3:]
    if len(y) == 4 and len(m) == 2 and len(d) == 2 and (y + m + d).isdigit():
        return int(y), int(m), int(d)
    return None


@register("ymd_channel_time")
def _parse_ymd_channel_time(path: str) -> ParseResult:
    st = "ymd_channel_time"
    p = PurePath(path)
    m = FILENAME_RE.match(p.name)
    if not m:
        return ParseError(path, st, BAD_FILENAME, f"filename does not match pattern: {p.name}")
    key, ymd, hms = m.groups()
    try:
        local = datetime.strptime(ymd + hms, "%Y%m%d%H%M%S").replace(tzinfo=TAIPEI)
    except ValueError:
        return ParseError(path, st, INVALID_TIMESTAMP, f"invalid date/time: {ymd}_{hms}")
    warnings: tuple[str, ...] = ()
    dd = _dir_date(p)
    if dd is not None and dd != (local.year, local.month, local.day):
        warnings = (DIR_DATE_MISMATCH,)
    return ParsedFile(path, st, key.lower(), local.astimezone(UTC), warnings)
