"""每 10 分鐘磁碟檢查（TK-41，Spec 9）。≥ 85% 寫 warn log，不外送告警。"""

import logging

from api.app.disk import DISK_WARN_PCT, disk_used_pct

log = logging.getLogger("radio.worker.monitor")


def check_disk(path: str | None = None) -> float | None:
    pct = disk_used_pct(path)
    if pct is not None and pct >= DISK_WARN_PCT:
        log.warning("disk usage %.1f%% is at or above %.0f%%", pct, DISK_WARN_PCT)
    return pct
