"""TK-37：匯入紀錄列表與手動觸發。T-013、已有 running → 409、audit。"""

import os
import re
import time
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import create_engine, delete, select
from sqlalchemy.orm import sessionmaker

from api.app.models import (
    AuditLog,
    Channel,
    ImportJob,
    Recording,
    Transcription,
)
from worker.tests.audio import make_mp3

AUTH = {"X-Remote-User": "admin"}
TIME_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
FIELDS = {
    "id", "trigger", "status", "scan_roots", "started_at", "finished_at",
    "files_seen", "files_imported", "files_skipped", "files_failed", "errors",
}


def _clear(s):
    s.execute(delete(ImportJob))
    s.flush()


def _audits(s, target_id):
    return s.scalars(
        select(AuditLog).where(
            AuditLog.action == "import.manual_trigger",
            AuditLog.target_id == target_id,
        )
    ).all()


def test_list_pagination_and_time_format(client, db_session):
    _clear(db_session)
    base = datetime(2026, 11, 4, 1, 30, 15, 654321, tzinfo=UTC)
    rows = []
    for i, status in enumerate(("succeeded", "partial", "failed")):
        job = ImportJob(
            trigger="schedule" if i else "manual",
            status=status,
            scan_roots=["/audio"],
            started_at=base + timedelta(minutes=i),
            finished_at=base + timedelta(minutes=i, seconds=2),
            files_seen=i,
            files_imported=1 if i == 0 else 0,
            files_skipped=0,
            files_failed=0 if i == 0 else 1,
            errors=[] if i == 0 else [{"path": f"/audio/{i}.mp3", "reason": "IO_ERROR"}],
        )
        db_session.add(job)
        rows.append(job)
    db_session.flush()

    page1 = client.get("/api/admin/import-jobs", headers=AUTH, params={"page_size": 2})
    assert page1.status_code == 200
    body = page1.json()
    assert body["page"] == 1 and body["page_size"] == 2 and body["total"] == 3
    assert [i["id"] for i in body["items"]] == [str(rows[2].id), str(rows[1].id)]
    assert body["items"][0]["started_at"] == "2026-11-04T01:32:15Z"
    assert TIME_RE.fullmatch(body["items"][0]["started_at"])
    assert TIME_RE.fullmatch(body["items"][0]["finished_at"])
    assert set(body["items"][0]) == FIELDS
    assert body["items"][0]["errors"] == [{"path": "/audio/2.mp3", "reason": "IO_ERROR"}]

    page2 = client.get(
        "/api/admin/import-jobs", headers=AUTH, params={"page": 2, "page_size": 2},
    )
    assert page2.status_code == 200
    assert page2.json()["total"] == 3
    assert [i["id"] for i in page2.json()["items"]] == [str(rows[0].id)]

    empty = client.get("/api/admin/import-jobs", headers=AUTH)
    assert empty.status_code == 200
    assert empty.json()["page"] == 1 and empty.json()["page_size"] == 50
    assert empty.json()["total"] == 3


def test_bad_page_params_400(client):
    for params in ({"page_size": 201}, {"page_size": 0}, {"page_size": "abc"}, {"page": 0}):
        r = client.get("/api/admin/import-jobs", headers=AUTH, params=params)
        assert r.status_code == 400, params
        assert r.json()["error"]["code"] == "VALIDATION_ERROR"


def test_running_job_409_without_audit(client, db_session):
    _clear(db_session)
    job = ImportJob(
        trigger="schedule", status="running", scan_roots=["/audio"],
        started_at=datetime(2026, 11, 4, 1, 0, tzinfo=UTC),
    )
    db_session.add(job)
    db_session.flush()
    r = client.post("/api/admin/import-jobs", headers=AUTH)
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "CONFLICT"
    assert r.json()["error"]["message"] == "已有進行中的匯入"
    assert db_session.get(ImportJob, job.id).status == "running"
    assert _audits(db_session, str(job.id)) == []


def test_lock_held_409(client, db_session):
    """TK-10 拿不到 advisory lock 時本輪 skipped；API 回 409。"""
    from sqlalchemy import text

    from worker.importer.job import LOCK_KEY

    _clear(db_session)
    url = os.environ["TEST_DATABASE_URL"]
    saved = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = url
    engine = create_engine(url)
    conn = engine.connect()
    try:
        with sessionmaker(engine)() as s:
            s.execute(delete(ImportJob).where(ImportJob.status == "running"))
            s.commit()
        assert conn.execute(text("SELECT pg_try_advisory_lock(:k)"), {"k": LOCK_KEY}).scalar()
        conn.commit()
        r = client.post("/api/admin/import-jobs", headers=AUTH)
        assert r.status_code == 409
        assert r.json()["error"]["code"] == "CONFLICT"
        assert db_session.scalars(select(AuditLog).where(
            AuditLog.action == "import.manual_trigger")).all() == []
    finally:
        conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": LOCK_KEY})
        conn.commit()
        conn.close()
        engine.dispose()
        if saved is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = saved


def test_T013_manual_trigger_imports_new_mp3(client, db_session, tmp_path):
    url = os.environ["TEST_DATABASE_URL"]
    src, store = tmp_path / "audio", tmp_path / "store"
    src.mkdir()
    store.mkdir()
    saved = {k: os.environ.get(k) for k in ("DATABASE_URL", "IMPORT_ROOTS", "STORAGE_ROOT")}
    os.environ["DATABASE_URL"] = url
    os.environ["IMPORT_ROOTS"] = str(src)
    os.environ["STORAGE_ROOT"] = str(store)
    engine = create_engine(url)
    factory = sessionmaker(engine)
    channel_id = None
    try:
        with factory() as s:
            ch = Channel(channel_key="tk37", name="匯入測試", is_active=True)
            s.add(ch)
            s.commit()
            channel_id = ch.id
        path = make_mp3(src / "2026/11/04/tk37_20261104_093015.mp3")
        now = time.time()
        os.utime(path, (now - 600, now - 600))

        r = client.post("/api/admin/import-jobs", headers=AUTH)
        assert r.status_code == 202, r.text
        body = r.json()
        assert set(body) == FIELDS
        assert body["trigger"] == "manual" and body["status"] == "succeeded"
        assert body["files_seen"] == 1 and body["files_imported"] == 1
        assert body["files_failed"] == 0 and body["errors"] == []
        assert body["scan_roots"] == [str(src)]
        assert TIME_RE.fullmatch(body["started_at"])
        assert TIME_RE.fullmatch(body["finished_at"])
        job_id = uuid.UUID(body["id"])

        with factory() as s:
            rec = s.scalars(select(Recording).where(Recording.channel_id == channel_id)).one()
            tr = s.scalars(
                select(Transcription).where(Transcription.recording_id == rec.id)
            ).one()
            assert rec.import_job_id == job_id and tr.status == "pending"
            assert (store / rec.storage_key).is_file()

        audits = _audits(db_session, body["id"])
        assert len(audits) == 1
        assert audits[0].actor == "admin"
        assert audits[0].target_type == "import_job"
        assert audits[0].summary == {"before": None, "after": {"status": "succeeded"}}
        assert "tk37_20261104" not in str(audits[0].summary)

        listed = client.get("/api/admin/import-jobs", headers=AUTH)
        assert listed.status_code == 200
        assert listed.json()["items"][0]["id"] == body["id"]
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        if channel_id is not None:
            with factory() as s:
                rec_ids = select(Recording.id).where(Recording.channel_id == channel_id)
                s.execute(delete(Transcription).where(Transcription.recording_id.in_(rec_ids)))
                s.execute(delete(Recording).where(Recording.channel_id == channel_id))
                s.execute(delete(ImportJob))
                s.execute(delete(Channel).where(Channel.id == channel_id))
                s.commit()
        engine.dispose()


def test_unauthenticated_401(client):
    missing = client.get("/api/admin/import-jobs")
    assert missing.status_code == 401
    assert missing.json()["error"] == {
        "code": "UNAUTHORIZED", "message": "未驗證", "details": {},
    }
    blank = client.post("/api/admin/import-jobs", headers={"X-Remote-User": " "})
    assert blank.status_code == 401
    assert blank.json()["error"]["message"] == "未驗證"
