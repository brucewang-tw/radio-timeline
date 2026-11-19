"""TK-48：測試資料標記、計數、刪除與 CLI。"""

import json
import os
import subprocess
import sys
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import create_engine, delete, select, text
from sqlalchemy.orm import sessionmaker

from api.app.models import AuditLog, Channel, Recording, Transcription
from api.tests.factory import channel, recording

AUTH = {"X-Remote-User": "admin"}
PATH = "/api/admin/test-data"


def _alembic(url: str, *args: str) -> None:
    env = os.environ.copy()
    env["DATABASE_URL"] = url
    root = Path(__file__).resolve().parents[2]
    proc = subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=root, env=env, capture_output=True, text=True, timeout=60,
    )
    assert proc.returncode == 0, proc.stderr


def test_T058_migration_marks_demo_prefix():
    url = os.environ["TEST_DATABASE_URL"]
    _alembic(url, "downgrade", "0001")
    engine = create_engine(url)
    cid = uuid.uuid4()
    demo_id = uuid.uuid4()
    real_id = uuid.uuid4()
    started = datetime(2026, 11, 1, tzinfo=UTC)
    try:
        with engine.begin() as conn:
            conn.execute(text(
                "INSERT INTO channels (id, channel_key, name) VALUES (:id, 'migtd48', '遷移')"
            ), {"id": cid})
            for rid, source, digest, when in (
                (demo_id, "demo/mig", "a" * 64, started),
                (real_id, "/audio/mig-real.mp3", "b" * 64, started + timedelta(minutes=1)),
            ):
                conn.execute(text(
                    """
                    INSERT INTO recordings (
                        id, channel_id, source_path, file_size, file_mtime, content_hash,
                        storage_key, started_at, ended_at, duration_ms, status
                    ) VALUES (
                        :id, :cid, :source, 1, :started, :digest, :storage,
                        :started, :ended, 1000, 'imported'
                    )
                    """
                ), {
                    "id": rid, "cid": cid, "source": source, "digest": digest,
                    "storage": f"mig/{rid}.mp3", "started": when,
                    "ended": when + timedelta(seconds=1),
                })
        _alembic(url, "upgrade", "head")
        with engine.connect() as conn:
            flags = dict(conn.execute(text(
                "SELECT source_path, is_test FROM recordings WHERE id IN (:demo, :real)"
            ), {"demo": demo_id, "real": real_id}).all())
            channel_flag = conn.execute(text(
                "SELECT is_test FROM channels WHERE id = :id"
            ), {"id": cid}).scalar_one()
        assert flags["demo/mig"] is True
        assert flags["/audio/mig-real.mp3"] is False
        assert channel_flag is False
    finally:
        _alembic(url, "upgrade", "head")
        with engine.begin() as conn:
            conn.execute(text("DELETE FROM recordings WHERE id IN (:demo, :real)"),
                         {"demo": demo_id, "real": real_id})
            conn.execute(text("DELETE FROM channels WHERE id = :id"), {"id": cid})
        engine.dispose()


def test_T058_public_api_omits_is_test(client, db_session):
    ch = channel(db_session, key="pubtd")
    rec, _ = recording(db_session, ch, ago=timedelta(hours=1), is_test=True, text="示範")
    listed = client.get("/api/recordings", params={"channel_ids": str(ch.id)})
    assert listed.status_code == 200
    item = next(row for row in listed.json()["items"] if row["id"] == str(rec.id))
    assert "is_test" not in item
    channels = client.get("/api/channels")
    assert all("is_test" not in row for row in channels.json()["items"])


def test_T059_get_counts_only_test_rows(client, db_session, tmp_path, monkeypatch):
    monkeypatch.setenv("STORAGE_ROOT", str(tmp_path))
    real_ch = channel(db_session, key="real59")
    test_ch = channel(db_session, key="test59", is_test=True)
    empty = channel(db_session, key="empty59", is_test=True)
    recording(db_session, real_ch, ago=timedelta(hours=2), text="真", segments=[(0, 1, "真")])
    rec, _ = recording(
        db_session, test_ch, ago=timedelta(hours=1), is_test=True, text="測",
        segments=[(0, 1, "甲"), (1, 2, "乙")], storage_key="t59/a.mp3",
    )
    audio = tmp_path / rec.storage_key
    audio.parent.mkdir(parents=True)
    audio.write_bytes(b"mp3")
    body = client.get(PATH, headers=AUTH).json()
    assert body == {
        "recordings": 1,
        "transcriptions": 1,
        "segments": 2,
        "audio_files": 1,
        "channels_deletable": 1,
    }
    assert empty.is_test is True


def test_T060_bad_confirm_deletes_nothing(client, db_session):
    ch = channel(db_session, key="keep60", is_test=True)
    recording(db_session, ch, ago=timedelta(hours=3), is_test=True, text="留")
    before = client.get(PATH, headers=AUTH).json()
    for payload in (None, {}, {"confirm": "no"}, {"confirm": "delete-test-data"}):
        if payload is None:
            response = client.delete(PATH, headers=AUTH)
        else:
            response = client.request("DELETE", PATH, headers=AUTH, json=payload)
        assert response.status_code == 400, payload
        assert response.json()["error"]["code"] == "VALIDATION_ERROR"
    assert client.get(PATH, headers=AUTH).json() == before
    assert db_session.get(Channel, ch.id) is not None


def test_T061_confirm_purges_only_test_data(client, db_session, tmp_path, monkeypatch):
    monkeypatch.setenv("STORAGE_ROOT", str(tmp_path / "store"))
    store = tmp_path / "store"
    original = tmp_path / "import" / "real-original.mp3"
    original.parent.mkdir()
    original.write_bytes(b"original")
    real_ch = channel(db_session, key="real61")
    test_only = channel(db_session, key="only61", is_test=True)
    mixed = channel(db_session, key="mix61", is_test=True)
    real_rec, _ = recording(
        db_session, real_ch, ago=timedelta(hours=4), storage_key="real/keep.mp3",
        source_path=str(original),
    )
    (store / real_rec.storage_key).parent.mkdir(parents=True)
    (store / real_rec.storage_key).write_bytes(b"real-audio")
    test_rec, _ = recording(
        db_session, test_only, ago=timedelta(hours=2), is_test=True, text="刪",
        segments=[(0, 1, "刪")], storage_key="test/gone.mp3",
        source_path=str(original),
    )
    (store / test_rec.storage_key).parent.mkdir(parents=True)
    (store / test_rec.storage_key).write_bytes(b"test-audio")
    recording(db_session, mixed, ago=timedelta(hours=1), text="留在混合頻道")
    recording(db_session, mixed, ago=timedelta(minutes=30), is_test=True, text="混合裡的測試")

    blocked = store / "blocked"
    blocked.mkdir()
    blocked_rec, _ = recording(
        db_session, test_only, ago=timedelta(minutes=20), is_test=True,
        storage_key="blocked/stuck.mp3",
    )
    stuck = store / blocked_rec.storage_key
    stuck.write_bytes(b"stuck")
    stuck.parent.chmod(0o555)
    try:
        response = client.request(
            "DELETE", PATH, headers=AUTH, json={"confirm": "DELETE-TEST-DATA"},
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["recordings"] == 3
        assert body["transcriptions"] == 3
        assert body["segments"] == 1
        assert body["audio_files"] == 1
        assert body["channels_deletable"] == 1
        assert body["file_errors"] and body["file_errors"][0]["path"].endswith("stuck.mp3")
        assert not (store / test_rec.storage_key).exists()
        assert stuck.exists()
        assert (store / real_rec.storage_key).read_bytes() == b"real-audio"
        assert original.read_bytes() == b"original"
        assert db_session.get(Recording, test_rec.id) is None
        assert db_session.get(Recording, blocked_rec.id) is None
        assert db_session.get(Recording, real_rec.id) is not None
        assert db_session.get(Channel, test_only.id) is None
    finally:
        stuck.parent.chmod(0o755)

    assert db_session.get(Channel, mixed.id) is not None
    assert db_session.get(Channel, real_ch.id) is not None
    kept = db_session.scalar(select(Recording).where(Recording.channel_id == mixed.id))
    assert kept is not None and kept.is_test is False
    audits = db_session.scalars(select(AuditLog).where(AuditLog.action == "test_data.purge")).all()
    assert any(row.actor == "admin" and row.summary["recordings"] == 3 for row in audits)
    third = client.request("DELETE", PATH, headers=AUTH, json={"confirm": "DELETE-TEST-DATA"})
    assert third.status_code == 200
    assert third.json()["recordings"] == 0
    assert third.json()["transcriptions"] == 0
    assert third.json()["segments"] == 0
    assert third.json()["audio_files"] == 0
    assert third.json()["channels_deletable"] == 0
    assert third.json()["file_errors"] == []


def _cli(args: list[str], url: str, store: Path) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["DATABASE_URL"] = url
    env["STORAGE_ROOT"] = str(store)
    root = Path(__file__).resolve().parents[2]
    return subprocess.run(
        [sys.executable, "-m", "worker", *args],
        cwd=root, env=env, capture_output=True, text=True, timeout=60,
    )


def test_T062_cli_lists_without_yes_and_purges_with_yes(tmp_path):
    url = os.environ["TEST_DATABASE_URL"]
    store = tmp_path / "store"
    store.mkdir()
    engine = create_engine(url)
    factory = sessionmaker(engine)
    key = f"cli62{uuid.uuid4().hex[:8]}"
    try:
        with factory() as session:
            ch = Channel(channel_key=key, name="cli", is_test=True, is_active=True)
            session.add(ch)
            session.flush()
            started = datetime(2026, 11, 2, tzinfo=UTC)
            session.add(Recording(
                channel_id=ch.id, source_path=f"/audio/secret/{key}.mp3", file_size=1,
                file_mtime=started, content_hash=uuid.uuid4().hex + uuid.uuid4().hex,
                storage_key=f"{key}.mp3", started_at=started,
                ended_at=started + timedelta(seconds=1), duration_ms=1000, status="imported",
                audio_present=False, is_test=True,
            ))
            session.commit()
            cid = ch.id
        bad = _cli(["test-data", "nope"], url, store)
        assert bad.returncode == 2
        assert _cli(["test-data"], url, store).returncode == 2
        listed = _cli(["test-data", "list"], url, store)
        assert listed.returncode == 0, listed.stderr
        assert json.loads(listed.stdout)["recordings"] >= 1
        preview = _cli(["test-data", "purge"], url, store)
        assert preview.returncode == 0
        assert "未刪除" in preview.stderr
        with factory() as session:
            assert session.get(Channel, cid) is not None
            assert session.scalar(select(Recording).where(Recording.channel_id == cid)) is not None
        purged = _cli(["test-data", "purge", "--yes"], url, store)
        assert purged.returncode == 0, purged.stderr
        assert json.loads(purged.stdout)["recordings"] >= 1
        with factory() as session:
            assert session.get(Channel, cid) is None
            audit = session.scalars(select(AuditLog).where(
                AuditLog.action == "test_data.purge", AuditLog.actor == "cli",
            )).all()
            assert audit
    finally:
        with factory.begin() as session:
            session.execute(delete(Transcription).where(
                Transcription.recording_id.in_(select(Recording.id).where(
                    Recording.channel_id.in_(
                        select(Channel.id).where(Channel.channel_key == key)
                    )
                ))
            ))
            session.execute(delete(Recording).where(
                Recording.channel_id.in_(select(Channel.id).where(Channel.channel_key == key))
            ))
            session.execute(delete(Channel).where(Channel.channel_key == key))
        engine.dispose()


def test_requires_actor(client):
    assert client.get(PATH).status_code == 401
    denied = client.request("DELETE", PATH, json={"confirm": "DELETE-TEST-DATA"})
    assert denied.status_code == 401
    assert denied.json()["error"]["message"] == "未驗證"
