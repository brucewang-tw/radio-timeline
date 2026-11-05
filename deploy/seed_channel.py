"""頻道預置（TK-05 起；2026-11-05 依 Bruce 決定新增三個頻道，不做頻道 CRUD）。

可重複執行：以 channel_key 為衝突鍵 upsert，不會產生重複資料。
用法：DATABASE_URL=... uv run python deploy/seed_channel.py
"""

import os
import sys
from decimal import Decimal

from sqlalchemy import create_engine, text


def _ch(key: str, name: str, mhz: str, order: int) -> dict:
    return {"channel_key": key, "name": name, "frequency_mhz": Decimal(mhz), "sort_order": order}


CHANNELS = [
    _ch("145mhz", "緊急頻道", "145", 1),
    _ch("144880", "國道1號", "144.88", 2),
    _ch("144860", "國道3號", "144.86", 3),
    _ch("144680", "小車俱樂部", "144.68", 4),
]

UPSERT = text(
    """
    INSERT INTO channels (channel_key, name, frequency_mhz, sort_order, is_active)
    VALUES (:channel_key, :name, :frequency_mhz, :sort_order, :is_active)
    ON CONFLICT (channel_key) DO UPDATE SET
        name = EXCLUDED.name,
        frequency_mhz = EXCLUDED.frequency_mhz,
        sort_order = EXCLUDED.sort_order,
        is_active = EXCLUDED.is_active,
        updated_at = now()
    """
)


def main() -> int:
    url = os.environ.get("DATABASE_URL")
    if not url:
        print("DATABASE_URL is not set", file=sys.stderr)
        return 1
    engine = create_engine(url)
    with engine.begin() as conn:
        for ch in CHANNELS:
            conn.execute(UPSERT, {**ch, "is_active": True})
    engine.dispose()
    print("seeded channels " + ", ".join(c["channel_key"] for c in CHANNELS))
    return 0


if __name__ == "__main__":
    sys.exit(main())
