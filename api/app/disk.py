"""磁碟用量（TK-41／T-032）。health 與每 10 分鐘檢查共用。"""

import shutil

from api.app.config import storage_root

DISK_WARN_PCT = 85.0


def disk_used_pct(path: str | None = None) -> float | None:
    target = path or storage_root()
    try:
        usage = shutil.disk_usage(target)
    except OSError:
        return None
    if usage.total <= 0:
        return None
    return round(usage.used / usage.total * 100, 1)
