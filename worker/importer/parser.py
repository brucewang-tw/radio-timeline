"""檔名解析器（Spec 6.1／6.2 步驟 4–5）。純函式，不讀寫檔案系統或 DB。

parse(path, source_type="ymd_channel_time") -> ParsedFile | ParseError
airband 的時間用 import_timezone（預設 UTC）。舊版 ymd_channel_time 固定 Asia/Taipei。
掃描端用 parse_under_root：相對路徑剛好是 freq/YYYY/MM/DD/檔名才走 airband。
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path, PurePath
from zoneinfo import ZoneInfo

TAIPEI = ZoneInfo("Asia/Taipei")

BAD_FILENAME = "BAD_FILENAME"
BAD_FREQ_DIR = "BAD_FREQ_DIR"
INVALID_TIMESTAMP = "INVALID_TIMESTAMP"
DIR_DATE_MISMATCH = "DIR_DATE_MISMATCH"  # 警告：照常匯入（R-01）

FILENAME_RE = re.compile(r"^([A-Za-z0-9]{1,32})_(\d{8})_(\d{6})\.mp3$", re.IGNORECASE)
AIRBAND_RE = re.compile(r"^(.+)_(\d{8})_(\d{6})\.mp3$", re.IGNORECASE)
_FREQ_OK = re.compile(r"\d{6}|\d{7}")


@dataclass(frozen=True)
class ParsedFile:
    path: str
    source_type: str
    channel_key: str  # 已轉小寫；airband 為 freq_dir
    started_at: datetime  # tz-aware UTC
    warnings: tuple[str, ...] = field(default_factory=tuple)
    template: str | None = None
    frequency_mhz: Decimal | None = None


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


def parse(
    path: str | PurePath,
    source_type: str = "ymd_channel_time",
    *,
    import_timezone: str = "UTC",
) -> ParseResult:
    if source_type == "airband":
        return _parse_airband(str(path), import_timezone)
    try:
        fn = _PARSERS[source_type]
    except KeyError as exc:
        raise ValueError(f"unknown source_type: {source_type}") from exc
    return fn(str(path))


def parse_under_root(
    path: str | PurePath,
    root: str | PurePath,
    *,
    import_timezone: str = "UTC",
) -> ParseResult:
    """依掃描根目錄的相對路徑分派。

    剛好 `{freq_dir}/YYYY/MM/DD/檔名` 才是 airband。freq_dir 為 6／7 位數字，
    或不是舊版檔名（含底線、中文等）時走 airband，後者會得到 BAD_FREQ_DIR。
    多一層目錄且檔名仍是舊版正則（例如 `new/2026/11/04/twr_....mp3`）維持舊版解析，
    避免既有匯入路徑被當成壞的頻率目錄。
    """
    parts = Path(path).relative_to(root).parts
    if len(parts) == 5 and _is_date_dir(parts[1], parts[2], parts[3]):
        freq, name = parts[0], parts[4]
        if _FREQ_OK.fullmatch(freq) or freq.isdigit() or not FILENAME_RE.match(name):
            return parse(path, "airband", import_timezone=import_timezone)
    return parse(path, "ymd_channel_time")


def _is_date_dir(y: str, m: str, d: str) -> bool:
    return len(y) == 4 and len(m) == 2 and len(d) == 2 and (y + m + d).isdigit()


def _dir_date(p: PurePath) -> tuple[int, int, int] | None:
    parts = p.parent.parts
    if len(parts) < 3:
        return None
    y, m, d = parts[-3:]
    if _is_date_dir(y, m, d):
        return int(y), int(m), int(d)
    return None


def _freq_dir(p: PurePath) -> str | None:
    """日期目錄正上方那一層。路徑不像 `{freq}/YYYY/MM/DD/檔名` 時回 None。"""
    parts = p.parts
    if len(parts) >= 5 and _is_date_dir(parts[-4], parts[-3], parts[-2]):
        return parts[-5]
    return None


def _frequency_mhz(freq_dir: str) -> Decimal:
    scale = Decimal(1000) if len(freq_dir) == 6 else Decimal(10000)
    return Decimal(int(freq_dir)) / scale


def _parse_airband(path: str, import_timezone: str) -> ParseResult:
    st = "airband"
    p = PurePath(path)
    m = AIRBAND_RE.match(p.name)
    if not m:
        return ParseError(path, st, BAD_FILENAME, f"filename does not match pattern: {p.name}")
    template, ymd, hms = m.groups()
    freq = _freq_dir(p)
    if freq is None or not _FREQ_OK.fullmatch(freq):
        shown = freq if freq is not None else "(missing)"
        return ParseError(
            path, st, BAD_FREQ_DIR, f"frequency directory must be 6 or 7 digits: {shown}",
        )
    try:
        local = datetime.strptime(ymd + hms, "%Y%m%d%H%M%S").replace(
            tzinfo=ZoneInfo(import_timezone),
        )
    except ValueError:
        return ParseError(path, st, INVALID_TIMESTAMP, f"invalid date/time: {ymd}_{hms}")
    warnings: tuple[str, ...] = ()
    dd = _dir_date(p)
    if dd is not None and dd != (local.year, local.month, local.day):
        warnings = (DIR_DATE_MISMATCH,)
    return ParsedFile(
        path, st, freq, local.astimezone(UTC), warnings,
        template=template, frequency_mhz=_frequency_mhz(freq),
    )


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
