"""TK-45：匯入根目錄與 airband 時區。DB 蓋過環境變數，不自動掃描。"""

import os
import time
from datetime import UTC, datetime

from sqlalchemy import create_engine, delete, select
from sqlalchemy.orm import sessionmaker

from api.app.models import AuditLog, Channel, ImportJob, Recording, Setting, Transcription
from worker.config import WorkerSettings
from worker.importer.source import ROOTS_KEY, TIMEZONE_KEY, load_import_timezone
from worker.scheduler import import_tick
from worker.tests.audio import make_mp3

AUTH = {"X-Remote-User": "admin"}
PATH = "/api/admin/settings/import-source"
UTC_0130 = datetime(2026, 11, 11, 1, 30, 15, tzinfo=UTC)
TAIPEI_0130 = datetime(2026, 11, 10, 17, 30, 15, tzinfo=UTC)
_ENV_KEYS = ("IMPORT_ROOTS", "IMPORT_ALLOWED_BASES", "DATABASE_URL", "STORAGE_ROOT")


def _save_env():
    return {key: os.environ.get(key) for key in _ENV_KEYS}


def _restore_env(saved):
    for key, value in saved.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value


def _age(path, seconds=600):
    now = time.time()
    os.utime(path, (now - seconds, now - seconds))
    return path


def _setting(session, key):
    return session.get(Setting, key)


def test_T053_get_env_fallback_and_db(client, db_session, tmp_path):
    saved = _save_env()
    root = tmp_path / "audio"
    root.mkdir()
    try:
        os.environ["IMPORT_ROOTS"] = str(root)
        os.environ["IMPORT_ALLOWED_BASES"] = f"{root}:{tmp_path / 'other'}"
        assert _setting(db_session, ROOTS_KEY) is None
        assert _setting(db_session, TIMEZONE_KEY) is None
        got = client.get(PATH, headers=AUTH)
        assert got.status_code == 200
        body = got.json()
        assert body["source"] == "env"
        assert body["import_roots"] == [str(root)]
        assert body["import_timezone"] == "UTC"
        assert body["allowed_bases"] == [str(root), str(tmp_path / "other")]
        assert body["roots"] == [{
            "path": str(root),
            "exists": True,
            "readable": True,
            "last_scan_at": None,
            "last_job_status": None,
            "last_job_counts": None,
        }]
        assert _setting(db_session, ROOTS_KEY) is None
        assert load_import_timezone(db_session) == "UTC"

        started = datetime(2026, 11, 11, 7, 0, tzinfo=UTC)
        db_session.add(ImportJob(
            trigger="schedule", status="succeeded", scan_roots=[str(root)],
            started_at=started, finished_at=started,
            files_seen=10, files_imported=2, files_skipped=8, files_failed=0,
        ))
        db_session.add(Setting(
            key=ROOTS_KEY, value=[str(root)], updated_at=started, updated_by="admin",
        ))
        db_session.flush()
        db = client.get(PATH, headers=AUTH).json()
        assert db["source"] == "db"
        assert db["import_timezone"] == "UTC"
        assert db["roots"][0]["last_scan_at"] == "2026-11-11T07:00:00Z"
        assert db["roots"][0]["last_job_status"] == "succeeded"
        assert db["roots"][0]["last_job_counts"] == {
            "files_seen": 10, "files_imported": 2, "files_skipped": 8, "files_failed": 0,
        }
    finally:
        _restore_env(saved)


def test_T054_put_overrides_env_writes_audit_and_does_not_scan(client, db_session, tmp_path):
    saved = _save_env()
    base = tmp_path / "base"
    allowed = base / "export"
    other = tmp_path / "env-root"
    allowed.mkdir(parents=True)
    other.mkdir()
    try:
        os.environ["IMPORT_ROOTS"] = str(other)
        os.environ["IMPORT_ALLOWED_BASES"] = str(base)
        before_jobs = db_session.query(ImportJob).count()
        updated = client.put(PATH, headers=AUTH, json={"import_roots": [str(allowed)]})
        assert updated.status_code == 200, updated.text
        body = updated.json()
        assert body["source"] == "db"
        assert body["import_roots"] == [str(allowed.resolve())]
        assert body["import_timezone"] == "UTC"
        assert body["roots"][0]["exists"] is True and body["roots"][0]["readable"] is True
        assert db_session.query(ImportJob).count() == before_jobs
        assert _setting(db_session, ROOTS_KEY).value == [str(allowed.resolve())]
        log = db_session.scalars(
            select(AuditLog).where(AuditLog.action == "settings.import_source.update")
        ).all()[-1]
        assert log.actor == "admin" and log.target_type == "settings"
        assert log.summary["before"]["source"] == "env"
        assert log.summary["before"]["import_roots"] == [str(other)]
        assert log.summary["after"]["source"] == "db"
        assert log.summary["after"]["import_roots"] == [str(allowed.resolve())]
        assert log.summary["after"]["import_timezone"] == "UTC"

        only_tz = client.put(PATH, headers=AUTH, json={"import_timezone": "Asia/Taipei"})
        assert only_tz.status_code == 200
        assert only_tz.json()["import_roots"] == [str(allowed.resolve())]
        assert only_tz.json()["import_timezone"] == "Asia/Taipei"
        assert db_session.query(ImportJob).count() == before_jobs
    finally:
        _restore_env(saved)


def test_T055_rejects_bad_roots_and_timezone_without_changing_settings(
    client, db_session, tmp_path,
):
    saved = _save_env()
    base = tmp_path / "audio"
    sibling = tmp_path / "audio2"
    outside = tmp_path / "outside"
    blocked = base / "blocked"
    base.mkdir()
    sibling.mkdir()
    outside.mkdir()
    blocked.mkdir()
    link = base / "link"
    link.symlink_to(outside)
    blocked.chmod(0)
    try:
        os.environ["IMPORT_ALLOWED_BASES"] = str(base)
        os.environ["IMPORT_ROOTS"] = str(base)
        missing = client.get(PATH)
        assert missing.status_code == 401
        assert missing.json()["error"]["message"] == "未驗證"
        denied = client.put(PATH, json={"import_timezone": "UTC"})
        assert denied.status_code == 401
        assert _setting(db_session, ROOTS_KEY) is None
        assert _setting(db_session, TIMEZONE_KEY) is None

        bad = [
            {"import_roots": [str(sibling)]},
            {"import_roots": [str(base / ".." / "outside")]},
            {"import_roots": [str(link)]},
            {"import_roots": [str(base / "missing")]},
            {"import_roots": [str(blocked)]},
            {"import_roots": ["relative/path"]},
            {"import_roots": []},
            {"import_timezone": "Mars"},
            {"import_timezone": "utc"},
        ]
        for body in bad:
            response = client.put(PATH, headers=AUTH, json=body)
            assert response.status_code == 400, body
            assert response.json()["error"]["code"] == "VALIDATION_ERROR"
        assert _setting(db_session, ROOTS_KEY) is None
        assert _setting(db_session, TIMEZONE_KEY) is None

        ok = client.put(
            PATH, headers=AUTH, json={"import_roots": [str(base)], "import_timezone": "UTC"},
        )
        assert ok.status_code == 200, ok.text
        stored = list(_setting(db_session, ROOTS_KEY).value)
        tz = _setting(db_session, TIMEZONE_KEY).value
        for body in bad:
            response = client.put(PATH, headers=AUTH, json=body)
            assert response.status_code == 400, body
        db_session.expire_all()
        assert _setting(db_session, ROOTS_KEY).value == stored
        assert _setting(db_session, TIMEZONE_KEY).value == tz
    finally:
        blocked.chmod(0o755)
        _restore_env(saved)


def _clean_real(factory, root, keys):
    with factory() as session:
        channel_ids = select(Channel.id).where(Channel.channel_key.in_(keys))
        recording_ids = select(Recording.id).where(Recording.channel_id.in_(channel_ids))
        session.execute(delete(Transcription).where(Transcription.recording_id.in_(recording_ids)))
        session.execute(delete(Recording).where(Recording.channel_id.in_(channel_ids)))
        session.execute(delete(ImportJob).where(ImportJob.scan_roots.contains([str(root)])))
        session.execute(delete(Channel).where(Channel.channel_key.in_(keys)))
        session.execute(delete(Setting).where(Setting.key.in_([ROOTS_KEY, TIMEZONE_KEY])))
        session.execute(delete(AuditLog).where(AuditLog.action.in_([
            "settings.import_source.update", "channel.create", "import.manual_trigger",
        ])))
        session.commit()


def test_T051_timezone_applies_to_new_airband_only(tmp_path):
    url = os.environ["TEST_DATABASE_URL"]
    db_root = tmp_path / "db"
    env_root = tmp_path / "env"
    store = tmp_path / "store"
    db_root.mkdir()
    env_root.mkdir()
    store.mkdir()
    engine = create_engine(url)
    factory = sessionmaker(engine)
    keys = ("118100", "121600", "ymdtz")
    _clean_real(factory, db_root, keys)
    try:
        with factory() as session:
            assert load_import_timezone(session) == "UTC"
            session.add(Setting(
                key=ROOTS_KEY, value=[str(db_root)],
                updated_at=datetime.now(UTC), updated_by="test",
            ))
            session.commit()
        _age(make_mp3(db_root / "118100/2026/11/11/TSA_Tower_20261111_013015.mp3"))
        _age(make_mp3(db_root / "2026/11/11/ymdtz_20261111_013015.mp3", freq=660))
        cfg = WorkerSettings(url, [str(env_root)], str(store))
        first = import_tick(factory, cfg, trigger="manual")
        assert first.status == "succeeded"
        with factory() as session:
            air = session.scalars(select(Recording).join(Channel).where(
                Channel.channel_key == "118100")).one()
            ymd = session.scalars(select(Recording).join(Channel).where(
                Channel.channel_key == "ymdtz")).one()
            assert air.started_at == UTC_0130 and air.source_type == "airband"
            assert ymd.started_at == TAIPEI_0130 and ymd.source_type == "ymd_channel_time"
            air_id = air.id
            session.add(Setting(
                key=TIMEZONE_KEY, value="Asia/Taipei",
                updated_at=datetime.now(UTC), updated_by="test",
            ))
            session.commit()
        _age(make_mp3(db_root / "121600/2026/11/11/TPE_Ground_20261111_013015.mp3", freq=880))
        second = import_tick(factory, cfg, trigger="manual")
        assert second.status == "succeeded"
        with factory() as session:
            assert session.get(Recording, air_id).started_at == UTC_0130
            ymd_again = session.scalars(select(Recording).join(Channel).where(
                Channel.channel_key == "ymdtz")).one()
            assert ymd_again.started_at == TAIPEI_0130
            later = session.scalars(select(Recording).join(Channel).where(
                Channel.channel_key == "121600")).one()
            assert later.started_at == TAIPEI_0130 and later.source_type == "airband"
    finally:
        _clean_real(factory, db_root, keys)
        engine.dispose()


def test_manual_trigger_scans_db_roots_not_env(client, tmp_path):
    url = os.environ["TEST_DATABASE_URL"]
    db_root = tmp_path / "db"
    env_root = tmp_path / "env"
    store = tmp_path / "store"
    for path in (db_root, env_root, store):
        path.mkdir()
    engine = create_engine(url)
    factory = sessionmaker(engine)
    saved = _save_env()
    _clean_real(factory, db_root, ("manualtz",))
    try:
        with factory() as session:
            session.add(Setting(
                key=ROOTS_KEY, value=[str(db_root)],
                updated_at=datetime.now(UTC), updated_by="test",
            ))
            session.commit()
        _age(make_mp3(db_root / "2026/11/04/manualtz_20261104_093015.mp3"))
        os.environ["DATABASE_URL"] = url
        os.environ["IMPORT_ROOTS"] = str(env_root)
        os.environ["STORAGE_ROOT"] = str(store)
        response = client.post("/api/admin/import-jobs", headers=AUTH)
        assert response.status_code == 202, response.text
        body = response.json()
        assert body["scan_roots"] == [str(db_root)]
        assert body["files_imported"] == 1 and body["files_seen"] == 1
    finally:
        _clean_real(factory, db_root, ("manualtz",))
        engine.dispose()
        _restore_env(saved)
