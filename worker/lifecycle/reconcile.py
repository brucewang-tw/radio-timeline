"""音訊檔是否還在（TK-54）。

列出 audio_present 但檔案不存在的錄音。不加 --apply 不改資料。
--apply 才把這些列改成 audio_present=false，並寫一筆 recording.audio_missing。
"""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from api.app.audit import write_audit
from api.app.models import Channel, Recording
from api.app.timefmt import iso
from worker.lifecycle.purge import _storage_file


def reconcile_missing_audio(
    session: Session,
    storage_root: str | Path,
    *,
    apply: bool,
) -> dict:
    rows = session.execute(
        select(Recording, Channel.channel_key)
        .join(Channel, Channel.id == Recording.channel_id)
        .where(Recording.audio_present.is_(True))
        .order_by(Recording.started_at, Channel.channel_key)
    ).all()
    root = Path(storage_root)
    missing: list[dict] = []
    targets: list[Recording] = []
    for rec, channel_key in rows:
        path = _storage_file(root, rec.storage_key)
        if path is not None and path.is_file():
            continue
        targets.append(rec)
        missing.append({
            "channel_key": channel_key,
            "started_at": iso(rec.started_at),
            "storage_key": rec.storage_key,
        })
    applied = False
    if apply and targets:
        for rec in targets:
            rec.audio_present = False
        write_audit(
            session,
            actor="system",
            action="recording.audio_missing",
            target_type="recording",
            summary={"count": len(targets)},
        )
        session.commit()
        applied = True
    return {"count": len(missing), "applied": applied, "items": missing}
