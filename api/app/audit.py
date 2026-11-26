"""共用 audit 寫入（TK-33，Spec 4.7／SDD 4.7）。

每次呼叫插入一列 audit_log。summary 只存前後值（例如 ``{"from": 14, "to": 45}``），
不存逐字稿全文 diff，也沒有歷程表。flush 後由呼叫端 commit，以便和業務變更同一筆交易。
"""

from datetime import UTC, datetime
from ipaddress import ip_address

from sqlalchemy.orm import Session

from api.app.models import AuditLog

# Spec 4.7 action 列舉。篩選與寫入都只用這組。
ACTIONS = frozenset(
    {
        "channel.create",
        "channel.update",
        "channel.delete",
        "settings.retention.update",
        "settings.import_source.update",
        "transcription.edit",
        "transcription.retry",
        "import.manual_trigger",
        "recording.audio_purged",
        "recording.audio_missing",
        "test_data.purge",
        "alert.test",
    }
)

# 這些鍵代表全文 diff／逐字稿歷程，不該進 summary。
_DIFF_KEYS = frozenset({"diff", "full_text", "patch", "transcript", "segments"})


def write_audit(
    session: Session,
    *,
    actor: str,
    action: str,
    target_type: str,
    target_id: str | None = None,
    summary: dict | None = None,
    source_ip: str | None = None,
    occurred_at: datetime | None = None,
) -> AuditLog:
    """插入一筆 audit_log。summary 省略時為 {}。"""
    if action not in ACTIONS:
        raise ValueError(f"unknown audit action: {action}")
    name = actor.strip()
    if not name or len(name) > 64 or any(ord(ch) < 32 or ch == "\x7f" for ch in name):
        raise ValueError("actor must be 1..64 characters without control characters")
    if not target_type or len(target_type) > 32:
        raise ValueError("target_type must be 1..32 characters")
    if target_id is not None and len(target_id) > 64:
        raise ValueError("target_id must be at most 64 characters")

    row = AuditLog(
        occurred_at=_occurred_at(occurred_at),
        actor=name,
        action=action,
        target_type=target_type,
        target_id=target_id,
        summary=_summary(summary),
        source_ip=_source_ip(source_ip),
    )
    session.add(row)
    session.flush()
    return row


def _summary(summary: dict | None) -> dict:
    if summary is None:
        return {}
    if not isinstance(summary, dict):
        raise TypeError("summary must be an object of before/after values")
    bad = _DIFF_KEYS & set(summary)
    if bad:
        raise ValueError(
            "summary must contain before/after values only, not a full-text diff: "
            + ", ".join(sorted(bad))
        )
    return dict(summary)


def _source_ip(value: str | None) -> str | None:
    if value is None or value == "":
        return None
    try:
        return str(ip_address(value))
    except ValueError:
        raise ValueError("source_ip must be an IP address") from None


def _occurred_at(value: datetime | None) -> datetime:
    if value is None:
        return datetime.now(UTC)
    if value.tzinfo is None:
        raise ValueError("occurred_at must be timezone-aware")
    return value.astimezone(UTC)
