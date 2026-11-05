"""UTC ISO 8601 輸出（Spec 3）：秒為單位、無小數秒、Z 結尾。"""

from datetime import UTC, datetime


def iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    return dt.astimezone(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")
