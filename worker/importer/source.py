"""匯入根目錄與 airband 時區（TK-45）。

settings.import_roots 是 json 字串陣列，存在且非空就蓋過 IMPORT_ROOTS。
settings.import_timezone 是 json 字串，只給 airband；沒有或不合法就用 UTC。
舊版 ymd_channel_time 不讀這個值。
"""

from __future__ import annotations

import os
import re

from sqlalchemy.orm import Session

from api.app.models import Setting

ROOTS_KEY = "import_roots"
TIMEZONE_KEY = "import_timezone"
TIMEZONES = frozenset({"UTC", "Asia/Taipei"})
DEFAULT_TIMEZONE = "UTC"
DEFAULT_ALLOWED_BASE = "/audio"


def env_roots() -> list[str]:
    raw = os.environ.get("IMPORT_ROOTS", "/audio")
    return [part.strip() for part in raw.split(",") if part.strip()]


def allowed_bases() -> list[str]:
    raw = os.environ.get("IMPORT_ALLOWED_BASES", DEFAULT_ALLOWED_BASE)
    parts = [part.strip() for part in re.split(r"[:,]", raw) if part.strip()]
    absolute = [part for part in parts if os.path.isabs(part)]
    return absolute or [DEFAULT_ALLOWED_BASE]


def load_import_roots(session: Session) -> tuple[list[str], str]:
    row = session.get(Setting, ROOTS_KEY)
    value = row.value if row is not None else None
    if isinstance(value, list) and value and all(isinstance(item, str) and item for item in value):
        return list(value), "db"
    return env_roots(), "env"


def load_import_timezone(session: Session) -> str:
    row = session.get(Setting, TIMEZONE_KEY)
    value = row.value if row is not None else None
    if isinstance(value, str) and value in TIMEZONES:
        return value
    return DEFAULT_TIMEZONE


def effective_import(
    session: Session, env_fallback: list[str] | None = None,
) -> tuple[list[str], str, str]:
    """回傳 (roots, timezone, source)。source 是 db 或 env，只看根目錄從哪來。"""
    roots, source = load_import_roots(session)
    if source == "env" and env_fallback is not None:
        roots = list(env_fallback)
    return roots, load_import_timezone(session), source
