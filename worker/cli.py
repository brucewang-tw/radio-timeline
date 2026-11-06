"""Worker 命令列操作（TK-15：手動重試）。

A 版改由 API 重試（TK-35）。CLI 保留為維運備用（P-12），規則不變：
僅 failed／completed，completed 要 --force。
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy.orm import sessionmaker

from api.app.manual_retry import reset_for_manual_retry
from api.app.models import Transcription

RETRYABLE = {"failed", "completed"}


@dataclass
class RetryResult:
    ok: bool
    code: int  # CLI 結束碼：0 成功；2 找不到；3 狀態不允許；4 completed 未加 --force
    message: str
    status: str | None = None
    retry_count: int | None = None


def retry_transcription(factory: sessionmaker, tid: str, force: bool = False) -> RetryResult:
    """failed／completed → pending、retry_count=0；processing 等其他狀態拒絕。"""
    try:
        key = uuid.UUID(tid)
    except ValueError:
        return RetryResult(False, 2, f"不是有效的 transcription id：{tid}")
    with factory.begin() as s:
        t = s.get(Transcription, key, with_for_update=True)
        if t is None:
            return RetryResult(False, 2, f"找不到 transcription {tid}")
        if t.status not in RETRYABLE:
            return RetryResult(False, 3, f"狀態為 {t.status}，不可手動重試（僅 failed／completed）",
                               t.status, t.retry_count)
        if t.status == "completed" and not force:
            return RetryResult(False, 4, "已 completed；重新轉錄會覆寫結果（含人工修改），"
                               "確認請加 --force", t.status, t.retry_count)
        reset_for_manual_retry(t)
        return RetryResult(True, 0, "已重置為 pending", "pending", 0)
