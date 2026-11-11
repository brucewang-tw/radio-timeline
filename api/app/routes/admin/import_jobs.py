"""管理端匯入紀錄（TK-37，Spec 4.5／5.3／7.2）。

GET 分頁列出 import_jobs。POST 把 TK-10 的手動觸發包成 API（不改匯入模組）。
已有 status=running，或 advisory lock 被佔用（本輪 skipped）→ 409，不寫 audit。
成功觸發後寫 import.manual_trigger，summary 只記狀態前後值。
"""

from ipaddress import ip_address

from fastapi import APIRouter, Request
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker

from api.app.actor import Actor
from api.app.audit import write_audit
from api.app.config import database_url
from api.app.db import DbSession
from api.app.errors import ApiError
from api.app.models import ImportJob
from api.app.timefmt import iso
from worker.config import WorkerSettings
from worker.importer.job import run_import_job
from worker.importer.source import effective_import

_MAX_PAGE_SIZE = 200


def mount(router: APIRouter) -> None:
    """掛到已套用 require_actor 的 admin router。"""

    @router.get("/import-jobs")
    def list_import_jobs(s: DbSession, page: int = 1, page_size: int = 50):
        if page < 1:
            raise ApiError(400, "page 必須是正整數", {"field": "page"})
        if page_size < 1 or page_size > _MAX_PAGE_SIZE:
            raise ApiError(400, "page_size 必須介於 1 到 200", {"field": "page_size"})
        total = s.scalar(select(func.count()).select_from(ImportJob)) or 0
        rows = s.scalars(
            select(ImportJob)
            .order_by(ImportJob.started_at.desc().nulls_last(), ImportJob.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
        return {
            "items": [_out(row) for row in rows],
            "page": page,
            "page_size": page_size,
            "total": total,
        }

    @router.post("/import-jobs", status_code=202)
    def trigger_import(s: DbSession, actor: Actor, request: Request):
        if _running(s):
            raise ApiError(409, "已有進行中的匯入", {"field": "status"})
        outcome = _run_manual()
        if outcome.job_id is None or outcome.status == "skipped":
            raise ApiError(409, "已有進行中的匯入", {"field": "status"})
        job = s.get(ImportJob, outcome.job_id)
        if job is None:
            raise ApiError(500, "匯入工作未寫入")
        out = _out(job)
        write_audit(
            s, actor=actor, action="import.manual_trigger", target_type="import_job",
            target_id=str(job.id), source_ip=_client_ip(request),
            summary={"before": None, "after": {"status": job.status}},
        )
        s.commit()
        return out


def _running(s) -> bool:
    q = select(ImportJob.id).where(ImportJob.status == "running").limit(1)
    return s.scalar(q) is not None


def _run_manual():
    cfg = WorkerSettings.from_env()
    engine = create_engine(database_url(), pool_pre_ping=True)
    factory = sessionmaker(engine)
    try:
        with factory() as session:
            roots, timezone, _source = effective_import(session, cfg.import_roots)
        return run_import_job(
            factory, roots, cfg.storage_root, trigger="manual", import_timezone=timezone,
        )
    finally:
        engine.dispose()


def _out(row: ImportJob) -> dict:
    return {
        "id": str(row.id),
        "trigger": row.trigger,
        "status": row.status,
        "scan_roots": list(row.scan_roots),
        "started_at": iso(row.started_at),
        "finished_at": iso(row.finished_at),
        "files_seen": row.files_seen,
        "files_imported": row.files_imported,
        "files_skipped": row.files_skipped,
        "files_failed": row.files_failed,
        "errors": row.errors,
    }


def _client_ip(request: Request) -> str | None:
    host = request.client.host if request.client else None
    if not host:
        return None
    try:
        return str(ip_address(host))
    except ValueError:
        return None
