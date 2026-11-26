"""每 10 分鐘磁碟檢查（TK-41／TK-56）。≥ 85% 寫 warn log，並送 disk.high。"""

import logging

from api.app.disk import DISK_WARN_PCT, disk_used_pct

log = logging.getLogger("radio.worker.monitor")


def check_disk(path: str | None = None, factory=None) -> float | None:
    pct = disk_used_pct(path)
    if pct is not None and pct >= DISK_WARN_PCT:
        log.warning("disk usage %.1f%% is at or above %.0f%%", pct, DISK_WARN_PCT)
    if factory is not None:
        from worker.alerts import raise_disk

        with factory() as session:
            try:
                raise_disk(session, pct)
                session.commit()
            except Exception as exc:
                session.rollback()
                log.warning("disk alert failed: %s", type(exc).__name__)
    return pct
