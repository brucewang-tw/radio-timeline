"""SQLAlchemy ORM models — mirror Spec chapter 4 exactly (TK-03)."""

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    CHAR,
    BigInteger,
    Boolean,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, INET, JSONB, TIMESTAMP, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

TZ = TIMESTAMP(timezone=True)


class Base(DeclarativeBase):
    pass


def _uuid_pk() -> Mapped[uuid.UUID]:
    return mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )


def _created() -> Mapped[datetime]:
    return mapped_column(TZ, nullable=False, server_default=func.now())


def _updated() -> Mapped[datetime]:
    return mapped_column(TZ, nullable=False, server_default=func.now(), onupdate=func.now())


class Channel(Base):  # Spec 4.1
    __tablename__ = "channels"
    id: Mapped[uuid.UUID] = _uuid_pk()
    channel_key: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    frequency_mhz: Mapped[Decimal | None] = mapped_column(Numeric(9, 4))
    description: Mapped[str | None] = mapped_column(Text)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    # 測試／示範專用頻道。一鍵刪除只在該頻道已無任何錄音時才刪除。
    is_test: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _updated()


class ImportJob(Base):  # Spec 4.5
    __tablename__ = "import_jobs"
    id: Mapped[uuid.UUID] = _uuid_pk()
    trigger: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    scan_roots: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(TZ)
    finished_at: Mapped[datetime | None] = mapped_column(TZ)
    files_seen: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    files_imported: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    files_skipped: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    files_failed: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    errors: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    __table_args__ = (Index("ix_import_jobs_started_at", text("started_at DESC")),)


class Recording(Base):  # Spec 4.2
    __tablename__ = "recordings"
    id: Mapped[uuid.UUID] = _uuid_pk()
    channel_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("channels.id"), nullable=False
    )
    source_type: Mapped[str] = mapped_column(
        String(32), nullable=False, server_default="ymd_channel_time"
    )
    source_path: Mapped[str] = mapped_column(Text, nullable=False)
    file_size: Mapped[int] = mapped_column(BigInteger, nullable=False)
    file_mtime: Mapped[datetime] = mapped_column(TZ, nullable=False)
    content_hash: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    storage_key: Mapped[str] = mapped_column(Text, nullable=False)
    started_at: Mapped[datetime] = mapped_column(TZ, nullable=False)
    ended_at: Mapped[datetime] = mapped_column(TZ, nullable=False)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    audio_present: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("true")
    )
    audio_purged_at: Mapped[datetime | None] = mapped_column(TZ)
    is_test: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    import_job_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("import_jobs.id")
    )
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _updated()
    __table_args__ = (
        UniqueConstraint("channel_id", "started_at", name="uq_recordings_channel_started"),
        UniqueConstraint("content_hash", name="uq_recordings_content_hash"),
        Index("ix_recordings_started_at", "started_at"),
        Index("ix_recordings_source", "source_path", "file_size", "file_mtime"),
        Index("ix_recordings_audio_present_started", "audio_present", "started_at"),
    )


class Transcription(Base):  # Spec 4.3
    __tablename__ = "transcriptions"
    id: Mapped[uuid.UUID] = _uuid_pk()
    recording_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("recordings.id"), unique=True, nullable=False
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    full_text: Mapped[str | None] = mapped_column(Text)
    language: Mapped[str | None] = mapped_column(String(8))
    engine: Mapped[str | None] = mapped_column(String(64))
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    next_retry_at: Mapped[datetime | None] = mapped_column(TZ)
    last_error: Mapped[str | None] = mapped_column(Text)
    completed_at: Mapped[datetime | None] = mapped_column(TZ)
    edited_at: Mapped[datetime | None] = mapped_column(TZ)
    # 最近一次轉錄實際耗時（毫秒，不含排隊）。舊資料為 NULL。
    processing_ms: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _updated()
    __table_args__ = (Index("ix_transcriptions_status_next_retry", "status", "next_retry_at"),)


class TranscriptionSegment(Base):  # Spec 4.4
    __tablename__ = "transcription_segments"
    id: Mapped[uuid.UUID] = _uuid_pk()
    transcription_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("transcriptions.id", ondelete="CASCADE"), nullable=False
    )
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    start_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    end_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    __table_args__ = (
        UniqueConstraint("transcription_id", "sequence", name="uq_segments_transcription_seq"),
    )


class Setting(Base):  # Spec 4.6
    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[dict] = mapped_column(JSONB, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(TZ, nullable=False, server_default=func.now())
    updated_by: Mapped[str | None] = mapped_column(String(64))


class AlertEvent(Base):  # TK-56
    __tablename__ = "alert_events"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    alert_key: Mapped[str] = mapped_column(String(255), nullable=False)
    level: Mapped[str] = mapped_column(String(8), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    first_at: Mapped[datetime] = mapped_column(TZ, nullable=False)
    last_sent_at: Mapped[datetime | None] = mapped_column(TZ)
    resolved_at: Mapped[datetime | None] = mapped_column(TZ)
    __table_args__ = (
        Index(
            "uq_alert_events_open_key",
            "alert_key",
            unique=True,
            postgresql_where=text("resolved_at IS NULL"),
        ),
    )


class AuditLog(Base):  # Spec 4.7
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    occurred_at: Mapped[datetime] = mapped_column(TZ, nullable=False, server_default=func.now())
    actor: Mapped[str] = mapped_column(String(64), nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    target_type: Mapped[str] = mapped_column(String(32), nullable=False)
    target_id: Mapped[str | None] = mapped_column(String(64))
    summary: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    source_ip: Mapped[str | None] = mapped_column(INET)
    __table_args__ = (
        Index("ix_audit_log_occurred_at", text("occurred_at DESC")),
        Index("ix_audit_log_action_occurred_at", "action", text("occurred_at DESC")),
    )
