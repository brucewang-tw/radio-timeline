"""公開面共用查詢（F-007／Spec 5.2：公開面只取 completed）。worker 與 API 共用。"""

from sqlalchemy import select

from api.app.models import Transcription


def public_transcriptions():
    """自動公開條件：公開面只取 completed。"""
    return select(Transcription).where(Transcription.status == "completed")
