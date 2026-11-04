"""TK-10 整合測試：真 PostgreSQL、實際 commit（每個測試前後清表）。"""
import os
import threading
import time

import pytest
from sqlalchemy import create_engine, delete, select, text
from sqlalchemy.orm import sessionmaker

from api.app.models import Channel, ImportJob, Recording, Transcription
from worker.importer import job as jobmod
from worker.importer.job import run_import_job
from worker.tests.audio import make_mp3

NOW = time.time()


@pytest.fixture
def factory():
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL not set (needs real PostgreSQL)")
    eng = create_engine(url)
    f = sessionmaker(eng)

    def clean():
        with f() as s:
            s.execute(delete(Transcription))
            s.execute(delete(Recording))
            s.execute(delete(ImportJob))
            s.execute(delete(Channel).where(Channel.channel_key == "job"))
            s.commit()
    clean()
    with f() as s:
        s.add(Channel(channel_key="job", name="job", is_active=True))
        s.commit()
    yield f
    clean()
    eng.dispose()


def age(p, sec=600):
    os.utime(p, (NOW - sec, NOW - sec))
    return p


def run(f, src, store, now=NOW):
    return run_import_job(f, [str(src)], str(store), trigger="manual", now=now)


def job_row(f, jid):
    with f() as s:
        return s.get(ImportJob, jid)


def counts(f):
    with f() as s:
        return (s.query(Recording).count(), s.query(Transcription).count())


def test_T013_new_file_next_round(factory, tmp_path):
    src, store = tmp_path / "audio", tmp_path / "store"
    src.mkdir()
    o = run(factory, src, store)
    assert o.status == "succeeded" and counts(factory) == (0, 0)
    age(make_mp3(src / "2026/11/04/job_20261104_093015.mp3"))
    o = run(factory, src, store)
    j = job_row(factory, o.job_id)
    assert (j.status, j.trigger, j.files_seen, j.files_imported, j.files_failed) == \
        ("succeeded", "manual", 1, 1, 0)
    assert j.started_at <= j.finished_at and j.scan_roots == [str(src)]
    assert counts(factory) == (1, 1)
    with factory() as s:
        r = s.execute(select(Recording)).scalar_one()
        assert r.import_job_id == o.job_id and (store / r.storage_key).is_file()


def test_T014_rescan_skip(factory, tmp_path):
    src, store = tmp_path / "audio", tmp_path / "store"
    age(make_mp3(src / "2026/11/04/job_20261104_093015.mp3"))
    run(factory, src, store)
    o = run(factory, src, store)
    j = job_row(factory, o.job_id)
    assert (j.status, j.files_seen, j.files_imported, j.files_skipped) == ("succeeded", 1, 0, 1)
    assert counts(factory) == (1, 1)


def test_T037_part_renamed_next_round(factory, tmp_path):
    src, store = tmp_path / "audio", tmp_path / "store"
    final = src / "2026/11/04/job_20261104_093015.mp3"
    part = final.with_name(final.name + ".part")
    make_mp3(final).rename(part)
    age(part)
    o = run(factory, src, store)
    j = job_row(factory, o.job_id)
    assert (j.status, j.files_seen, j.errors) == ("succeeded", 0, []) and counts(factory) == (0, 0)
    part.rename(final)
    age(final)
    o = run(factory, src, store)
    assert job_row(factory, o.job_id).files_imported == 1 and counts(factory) == (1, 1)


def test_T040_dir_mismatch_still_succeeded(factory, tmp_path):
    src, store = tmp_path / "audio", tmp_path / "store"
    age(make_mp3(src / "2026/11/03/job_20261104_093015.mp3"))
    o = run(factory, src, store)
    j = job_row(factory, o.job_id)
    assert j.status == "succeeded" and j.files_imported == 1 and j.files_failed == 0
    assert [e["reason"] for e in j.errors] == ["DIR_DATE_MISMATCH"]


def test_partial_on_failed_file(factory, tmp_path):
    src, store = tmp_path / "audio", tmp_path / "store"
    age(make_mp3(src / "2026/11/04/job_20261104_093015.mp3"))
    bad = src / "2026/11/04/job_20261104_093020.mp3"
    bad.write_bytes(b"garbage")
    age(bad)
    o = run(factory, src, store)
    j = job_row(factory, o.job_id)
    assert (j.status, j.files_imported, j.files_failed) == ("partial", 1, 1)
    assert [(e["path"], e["reason"]) for e in j.errors] == [(str(bad), "INVALID_AUDIO")]


def test_missing_mount_failed(factory, tmp_path):
    o = run(factory, tmp_path / "nope", tmp_path / "store")
    j = job_row(factory, o.job_id)
    assert j.status == "failed" and j.errors[0]["path"] == str(tmp_path / "nope")


def test_errors_capped_200(factory, tmp_path):
    src = tmp_path / "audio"
    src.mkdir()
    for i in range(205):
        p = src / f"bad{i:03d}.mp3"
        p.write_bytes(b"x")
        age(p)
    o = run(factory, src, tmp_path / "store")
    j = job_row(factory, o.job_id)
    assert j.status == "partial" and j.files_failed == 205 and len(j.errors) == 200


def test_no_two_running(factory, tmp_path, monkeypatch):
    src, store = tmp_path / "audio", tmp_path / "store"
    age(make_mp3(src / "2026/11/04/job_20261104_093015.mp3"))
    started, release = threading.Event(), threading.Event()
    real_scan = jobmod.scan

    def slow_scan(*a, **k):
        started.set()
        release.wait(10)
        return real_scan(*a, **k)
    monkeypatch.setattr(jobmod, "scan", slow_scan)
    res = {}
    t = threading.Thread(target=lambda: res.setdefault("a", run(factory, src, store)))
    t.start()
    assert started.wait(10)
    with factory() as s:
        assert s.query(ImportJob).filter_by(status="running").count() == 1
    second = run(factory, src, store)  # 已有 running → 本輪跳過
    assert second.job_id is None and second.status == "skipped"
    release.set()
    t.join(10)
    assert res["a"].status == "succeeded"
    with factory() as s:
        assert s.query(ImportJob).count() == 1
        assert s.query(ImportJob).filter_by(status="running").count() == 0
        s.execute(text("select 1"))


def test_cli_import_once(factory, tmp_path):
    import subprocess
    import sys
    src, store = tmp_path / "audio", tmp_path / "store"
    age(make_mp3(src / "2026/11/04/job_20261104_093015.mp3"), 120)
    env = dict(os.environ, DATABASE_URL=os.environ["TEST_DATABASE_URL"],
               IMPORT_ROOTS=str(src), STORAGE_ROOT=str(store))
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    out = subprocess.run([sys.executable, "-m", "worker", "import-once"], cwd=root, env=env,
                         capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    assert '"status": "succeeded"' in out.stdout and counts(factory) == (1, 1)


def test_scheduler_config():
    from worker.config import WorkerSettings
    from worker.scheduler import build_scheduler
    url = os.environ.get("TEST_DATABASE_URL") or "postgresql+psycopg://x@localhost/x"
    sched = build_scheduler(WorkerSettings(url, ["/audio"], "/tmp/s"))
    j = sched.get_job("import")
    t = sched.get_job("transcribe")  # TK-13：轉錄 worker 每 10 秒輪詢
    assert t.trigger.interval.total_seconds() == 10 and t.max_instances == 1
    assert j.trigger.interval.total_seconds() == 300 and j.max_instances == 1 and j.coalesce
