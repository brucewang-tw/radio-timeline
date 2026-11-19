"""測試／示範資料計數與一鍵刪除（TK-48）。

只處理 is_test=true。刪 recordings 時連帶逐字稿與句子，並刪 STORAGE_ROOT 裡的複本。
不刪匯入目錄原檔。測試頻道只在已經沒有任何錄音時才刪。
檔案刪除失敗只記 log，不讓資料庫交易回滾。
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from api.app.audit import write_audit
from api.app.models import Channel, Recording, Transcription, TranscriptionSegment

log = logging.getLogger("radio.test_data")
CONFIRM = "DELETE-TEST-DATA"


def storage_root() -> Path:
    return Path(os.environ.get("STORAGE_ROOT", "/var/lib/radio-timeline/audio"))


def summarize(session: Session, root: Path | str | None = None) -> dict:
    """只計 is_test=true。audio_files 是 STORAGE_ROOT 裡現在存在的複本。"""
    root = Path(root) if root is not None else storage_root()
    recordings = session.scalars(select(Recording).where(Recording.is_test.is_(True))).all()
    rec_ids = [row.id for row in recordings]
    return {
        "recordings": len(recordings),
        "transcriptions": _count_transcriptions(session, rec_ids),
        "segments": _count_segments(session, rec_ids),
        "audio_files": sum(1 for row in recordings if _existing_copy(root, row) is not None),
        "channels_deletable": _deletable_channels(session),
    }


def purge(session: Session, root: Path | str | None = None, *, actor: str) -> dict:
    """刪除測試資料並寫 audit。回傳實際刪除筆數與 file_errors。"""
    root = Path(root) if root is not None else storage_root()
    recordings = session.scalars(select(Recording).where(Recording.is_test.is_(True))).all()
    rec_ids = [row.id for row in recordings]
    copies = [(row, _existing_copy(root, row)) for row in recordings]
    transcriptions = _count_transcriptions(session, rec_ids)
    segments = _count_segments(session, rec_ids)
    if rec_ids:
        session.execute(
            delete(TranscriptionSegment).where(
                TranscriptionSegment.transcription_id.in_(
                    select(Transcription.id).where(Transcription.recording_id.in_(rec_ids))
                )
            )
        )
        session.execute(delete(Transcription).where(Transcription.recording_id.in_(rec_ids)))
        session.execute(delete(Recording).where(Recording.id.in_(rec_ids)))
        session.flush()
    removed_channels = session.execute(
        delete(Channel).where(
            Channel.is_test.is_(True),
            Channel.id.not_in(select(Recording.channel_id)),
        )
    ).rowcount or 0
    file_errors: list[dict[str, str]] = []
    removed_files = 0
    for row, path in copies:
        if path is None:
            continue
        if _is_import_original(row, path):
            file_errors.append({"path": str(path), "message": "與匯入原檔相同，未刪除"})
            log.warning("refuse to delete import original %s", path)
            continue
        try:
            path.unlink()
            removed_files += 1
        except OSError as exc:
            file_errors.append({"path": str(path), "message": str(exc)})
            log.warning("test data file delete failed: %s", path, exc_info=True)
    deleted = {
        "recordings": len(rec_ids),
        "transcriptions": transcriptions,
        "segments": segments,
        "audio_files": removed_files,
        "channels_deletable": removed_channels,
    }
    write_audit(
        session,
        actor=actor,
        action="test_data.purge",
        target_type="test_data",
        # audit 拒絕 summary 鍵 segments（那是逐字稿歷程的保留字）。
        summary={
            "recordings": deleted["recordings"],
            "transcriptions": deleted["transcriptions"],
            "segment_count": deleted["segments"],
            "audio_files": deleted["audio_files"],
            "channels_deletable": deleted["channels_deletable"],
        },
    )
    session.commit()
    return deleted | {"file_errors": file_errors}


def _count_transcriptions(session: Session, rec_ids: list) -> int:
    if not rec_ids:
        return 0
    return session.scalar(
        select(func.count())
        .select_from(Transcription)
        .where(Transcription.recording_id.in_(rec_ids))
    ) or 0


def _count_segments(session: Session, rec_ids: list) -> int:
    if not rec_ids:
        return 0
    return session.scalar(
        select(func.count())
        .select_from(TranscriptionSegment)
        .join(Transcription, Transcription.id == TranscriptionSegment.transcription_id)
        .where(Transcription.recording_id.in_(rec_ids))
    ) or 0


def _deletable_channels(session: Session) -> int:
    return session.scalar(
        select(func.count()).select_from(Channel).where(
            Channel.is_test.is_(True),
            Channel.id.not_in(select(Recording.channel_id)),
        )
    ) or 0


def _storage_file(root: Path, key: str | None) -> Path | None:
    if not key or Path(key).is_absolute() or ".." in Path(key).parts:
        return None
    base = root.resolve()
    path = (base / key).resolve()
    try:
        path.relative_to(base)
    except ValueError:
        return None
    return path


def _existing_copy(root: Path, row: Recording) -> Path | None:
    path = _storage_file(root, row.storage_key)
    if path is not None and path.is_file():
        return path
    return None


def _is_import_original(row: Recording, path: Path) -> bool:
    source = Path(row.source_path)
    try:
        return source.is_file() and source.resolve() == path.resolve()
    except OSError:
        return False
