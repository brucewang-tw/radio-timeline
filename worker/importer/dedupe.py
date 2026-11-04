"""去重與時間衝突判斷（Spec 6.2 步驟 7–8，R-02）。

輸入 TK-07 的 Candidate，輸出 Decision（new／skip／update_path／error）交給 TK-09。
不碰已存在 recording 的 storage 檔案；唯一的 DB 寫入是 update_path 時更新
source_path、file_size、file_mtime（讓下一輪快速比對命中，不再重算 hash）。
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Literal

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from api.app.models import Recording
from worker.importer.scanner import Candidate, ImportError_

DUPLICATE_TIMESTAMP = "DUPLICATE_TIMESTAMP"
IO_ERROR = "IO_ERROR"
CHUNK = 1024 * 1024

Kind = Literal["new", "skip", "update_path", "error"]


@dataclass(frozen=True)
class Decision:
    kind: Kind
    candidate: Candidate
    content_hash: str | None = None
    recording_id: object | None = None  # skip/update_path：既有 recording
    reason: str | None = None  # error 時


@dataclass
class DedupeResult:
    decisions: list[Decision] = field(default_factory=list)
    errors: list[ImportError_] = field(default_factory=list)

    def add_error(self, path: str, reason: str, message: str = "") -> None:
        if any(e.path == path and e.reason == reason for e in self.errors):
            return  # 同一路徑同一 reason 每輪只記一筆
        self.errors.append(ImportError_(path, reason, message))

    def of(self, kind: Kind) -> list[Decision]:
        return [d for d in self.decisions if d.kind == kind]


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:  # 只讀
        while chunk := f.read(CHUNK):
            h.update(chunk)
    return h.hexdigest()


def decide_all(session: Session, candidates: Iterable[Candidate], *, apply: bool = True
               ) -> DedupeResult:
    res = DedupeResult()
    round_hash: dict[str, Candidate] = {}
    round_slot: dict[tuple, str] = {}
    for c in candidates:
        try:
            h = sha256_file(c.path)
        except OSError as exc:
            res.add_error(c.path, IO_ERROR, str(exc))
            res.decisions.append(Decision("error", c, reason=IO_ERROR))
            continue

        existing = session.execute(
            select(Recording.id, Recording.source_path).where(Recording.content_hash == h)
        ).first()
        if existing is not None:
            rid, old_path = existing
            if old_path == c.path:
                res.decisions.append(Decision("skip", c, h, rid))  # T-014
            else:
                if apply:
                    session.execute(
                        update(Recording).where(Recording.id == rid).values(
                            source_path=c.path, file_size=c.file_size, file_mtime=c.file_mtime
                        )
                    )
                res.decisions.append(Decision("update_path", c, h, rid))  # T-015
            continue
        if h in round_hash:  # 同輪內同內容第二份
            res.decisions.append(Decision("skip", c, h))
            continue

        slot = (c.channel_id, c.started_at)
        clash = session.execute(
            select(Recording.id).where(
                Recording.channel_id == c.channel_id, Recording.started_at == c.started_at
            )
        ).first()
        if clash is not None or slot in round_slot:  # R-02
            msg = f"channel_key={c.channel_key} started_at={c.started_at.isoformat()}"
            res.add_error(c.path, DUPLICATE_TIMESTAMP, msg)
            res.decisions.append(Decision("error", c, h, reason=DUPLICATE_TIMESTAMP))
            continue

        round_hash[h] = c
        round_slot[slot] = h
        res.decisions.append(Decision("new", c, h))
    return res
