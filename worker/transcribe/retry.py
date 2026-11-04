"""自動重試與逾時（TK-14，Spec 5.2／8；P-05：第 3 次失敗即 failed）。

失敗一次 retry_count+1、記 last_error：
- 第 1 次失敗 → retry_wait，next_retry_at = now + 1 分鐘
- 第 2 次失敗 → retry_wait，next_retry_at = now + 5 分鐘
- 第 3 次失敗 → failed（15 分鐘間隔不使用）
retry_wait 到 next_retry_at 後回到 pending。
單檔逾時 = max(音長 × 5, 120 秒)，逾時視為失敗。
"""

from __future__ import annotations

import threading
from datetime import datetime, timedelta

MAX_ATTEMPTS = 3
RETRY_DELAYS = {1: timedelta(minutes=1), 2: timedelta(minutes=5)}
TIMEOUT_FACTOR = 5
MIN_TIMEOUT_SECONDS = 120


def next_state(retry_count_after: int, now: datetime) -> tuple[str, datetime | None]:
    """失敗後（retry_count 已 +1）的狀態與 next_retry_at。"""
    if retry_count_after >= MAX_ATTEMPTS:
        return "failed", None
    return "retry_wait", now + RETRY_DELAYS[retry_count_after]


def timeout_seconds(duration_ms: int) -> float:
    return max(duration_ms / 1000 * TIMEOUT_FACTOR, MIN_TIMEOUT_SECONDS)


class TranscriptionTimeout(Exception):
    pass


def call_with_timeout(fn, timeout: float):
    """在背景執行緒執行 fn；逾時丟 TranscriptionTimeout 並回傳仍在跑的 thread 供呼叫端等待。

    回傳 (result, None)；逾時時 raise TranscriptionTimeout，exc.thread 為未結束的執行緒。
    """
    box: dict = {}

    def run():
        try:
            box["result"] = fn()
        except BaseException as e:  # noqa: BLE001
            box["error"] = e

    th = threading.Thread(target=run, name="transcribe-engine", daemon=True)
    th.start()
    th.join(timeout)
    if th.is_alive():
        exc = TranscriptionTimeout(f"transcription timed out after {timeout:.0f}s")
        exc.thread = th
        raise exc
    if "error" in box:
        raise box["error"]
    return box["result"]
