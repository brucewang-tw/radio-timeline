"""TK-05: 預置 B 版唯一頻道（Spec 14.1，不做頻道 CRUD）。

可重複執行：以 channel_key 為衝突鍵 upsert，不會產生重複資料。
用法：DATABASE_URL=... uv run python deploy/seed_channel.py
"""

import os
import sys
from decimal import Decimal

from sqlalchemy import create_engine, text

CHANNEL = {
    "channel_key": "145mhz",
    "name": "緊急頻道",
    "frequency_mhz": Decimal("145"),
    "sort_order": 1,
    "is_active": True,
}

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
        conn.execute(UPSERT, CHANNEL)
    engine.dispose()
    print(f"seeded channel {CHANNEL['channel_key']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
