"""管理端匯入來源與 airband 時區（TK-45）。

GET 不寫入。PUT 成功才寫 settings 與 audit，不啟動掃描、也不掛載。
可讀性以這個行程的使用者檢查；api 與 worker 都是 radio。
"""

from __future__ import annotations

import os
from datetime import UTC, datetime
from ipaddress import ip_address
from pathlib import Path

from fastapi import APIRouter, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from api.app.actor import Actor
from api.app.audit import write_audit
from api.app.db import DbSession
from api.app.errors import ApiError
from api.app.models import ImportJob, Setting
from api.app.timefmt import iso
from worker.importer.source import (
    ROOTS_KEY,
    TIMEZONE_KEY,
    TIMEZONES,
    allowed_bases,
    load_import_roots,
    load_import_timezone,
)

_ROOTS_MSG = "import_roots 必須是允許基底下、已存在且可讀的絕對目錄"
_TZ_MSG = "import_timezone 必須是 UTC 或 Asia/Taipei"


def mount(router: APIRouter) -> None:
    @router.get("/settings/import-source")
    def get_import_source(s: DbSession):
        return _view(s)

    @router.put("/settings/import-source")
    def put_import_source(body: dict, s: DbSession, actor: Actor, request: Request):
        roots, timezone = _parse(body)
        before = _snapshot(s)
        now = datetime.now(UTC)
        if roots is not None:
            _upsert(s, ROOTS_KEY, roots, actor, now)
        if timezone is not None:
            _upsert(s, TIMEZONE_KEY, timezone, actor, now)
        after = _snapshot(s)
        write_audit(
            s, actor=actor, action="settings.import_source.update", target_type="settings",
            target_id="import_source", source_ip=_client_ip(request),
            summary={"before": before, "after": after},
        )
        s.commit()
        return _view(s)


def _view(s: Session) -> dict:
    roots, source = load_import_roots(s)
    return {
        "import_roots": roots,
        "source": source,
        "allowed_bases": allowed_bases(),
        "import_timezone": load_import_timezone(s),
        "roots": [_root_status(s, path) for path in roots],
    }


def _snapshot(s: Session) -> dict:
    roots, source = load_import_roots(s)
    return {
        "import_roots": roots,
        "source": source,
        "import_timezone": load_import_timezone(s),
    }


def _root_status(s: Session, path: str) -> dict:
    target = Path(path)
    exists = target.exists()
    readable = (
        exists and target.is_dir() and os.access(target, os.R_OK) and os.access(target, os.X_OK)
    )
    job = s.scalars(
        select(ImportJob)
        .where(ImportJob.scan_roots.contains([path]))
        .order_by(ImportJob.started_at.desc().nulls_last(), ImportJob.id.desc())
        .limit(1)
    ).first()
    counts = None
    if job is not None:
        counts = {
            "files_seen": job.files_seen,
            "files_imported": job.files_imported,
            "files_skipped": job.files_skipped,
            "files_failed": job.files_failed,
        }
    scanned = None if job is None else (job.started_at or job.finished_at)
    return {
        "path": path,
        "exists": exists,
        "readable": readable,
        "last_scan_at": iso(scanned),
        "last_job_status": None if job is None else job.status,
        "last_job_counts": counts,
    }


def _parse(body: object) -> tuple[list[str] | None, str | None]:
    if not isinstance(body, dict):
        raise ApiError(400, "參數錯誤")
    unknown = set(body) - {"import_roots", "import_timezone"}
    if unknown:
        raise ApiError(400, "未知的欄位", {"field": sorted(unknown)[0]})
    if not body:
        raise ApiError(400, "至少要更新一個欄位")
    roots = _parse_roots(body["import_roots"]) if "import_roots" in body else None
    timezone = _parse_timezone(body["import_timezone"]) if "import_timezone" in body else None
    return roots, timezone


def _parse_roots(value: object) -> list[str]:
    if not isinstance(value, list) or not value:
        raise ApiError(400, _ROOTS_MSG, {"field": "import_roots"})
    bases = [Path(os.path.realpath(base)) for base in allowed_bases()]
    resolved: list[str] = []
    for item in value:
        if not isinstance(item, str) or not os.path.isabs(item.strip()):
            raise ApiError(400, _ROOTS_MSG, {"field": "import_roots"})
        path = Path(os.path.realpath(item.strip()))
        if not _under_base(path, bases) or not path.is_dir():
            raise ApiError(400, _ROOTS_MSG, {"field": "import_roots"})
        if not os.access(path, os.R_OK) or not os.access(path, os.X_OK):
            raise ApiError(400, _ROOTS_MSG, {"field": "import_roots"})
        text = str(path)
        if text not in resolved:
            resolved.append(text)
    return resolved


def _under_base(path: Path, bases: list[Path]) -> bool:
    for base in bases:
        try:
            path.relative_to(base)
        except ValueError:
            continue
        return True
    return False


def _parse_timezone(value: object) -> str:
    if not isinstance(value, str) or value not in TIMEZONES:
        raise ApiError(400, _TZ_MSG, {"field": "import_timezone"})
    return value


def _upsert(s: Session, key: str, value: object, actor: str, now: datetime) -> None:
    row = s.get(Setting, key)
    if row is None:
        s.add(Setting(key=key, value=value, updated_at=now, updated_by=actor))
    else:
        row.value = value
        row.updated_at = now
        row.updated_by = actor
    s.flush()


def _client_ip(request: Request) -> str | None:
    host = request.client.host if request.client else None
    if not host:
        return None
    try:
        return str(ip_address(host))
    except ValueError:
        return None
