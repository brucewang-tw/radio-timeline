"""手動重試的欄位重置（TK-15 CLI 與 TK-35 API 共用）。

只改狀態、retry_count、next_retry_at、last_error。不改逐字稿本文。
誰可以呼叫由 CLI 或 API 各自判斷。
"""

from api.app.models import Transcription


def reset_for_manual_retry(transcription: Transcription) -> None:
    transcription.status = "pending"
    transcription.retry_count = 0
    transcription.next_retry_at = None
    transcription.last_error = None
