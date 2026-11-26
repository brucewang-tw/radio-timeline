"""T-070 備份內容、權限與保留份數；T-072 目的地不可寫時不刪舊備份。"""

import hashlib
import json
import os
import stat
import subprocess
import sys
import uuid
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parents[1]
SECRET = "SuperSecretBackupPw"


def _alembic(url: str) -> None:
    env = os.environ.copy()
    env["DATABASE_URL"] = url
    proc = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=90,
    )
    assert proc.returncode == 0, proc.stderr


def _createdb(name: str, owner: str) -> None:
    proc = subprocess.run(
        ["sudo", "-u", "postgres", "createdb", "-O", owner, name],
        capture_output=True, text=True, timeout=30,
    )
    assert proc.returncode == 0, proc.stderr


def _dropdb(name: str) -> None:
    subprocess.run(
        ["sudo", "-u", "postgres", "dropdb", "--if-exists", "--force", name],
        capture_output=True, text=True, timeout=30, check=False,
    )


def _seed(url: str) -> None:
    engine = create_engine(url)
    channel_id = uuid.uuid4()
    recording_id = uuid.uuid4()
    transcription_id = uuid.uuid4()
    try:
        with engine.begin() as conn:
            conn.execute(text(
                "INSERT INTO channels (id, channel_key, name) VALUES (:id, 'bak53', '備份測試')"
            ), {"id": channel_id})
            conn.execute(text(
                """
                INSERT INTO recordings (
                    id, channel_id, source_path, file_size, file_mtime, content_hash,
                    storage_key, started_at, ended_at, duration_ms, status
                ) VALUES (
                    :id, :cid, 'demo/backup.mp3', 10, '2026-01-15T08:00:00Z', :digest,
                    'store/backup.mp3', '2026-01-15T08:00:00Z', '2026-01-15T08:00:02Z',
                    2000, 'ready'
                )
                """
            ), {"id": recording_id, "cid": channel_id, "digest": "a" * 64})
            conn.execute(text(
                """
                INSERT INTO transcriptions (id, recording_id, status, full_text)
                VALUES (:id, :rid, 'completed', '塔臺測試備份')
                """
            ), {"id": transcription_id, "rid": recording_id})
            conn.execute(text(
                """
                INSERT INTO transcription_segments
                    (transcription_id, sequence, start_ms, end_ms, text)
                VALUES
                    (:tid, 0, 0, 1000, '塔臺'),
                    (:tid, 1, 1000, 2000, '測試備份')
                """
            ), {"tid": transcription_id})
    finally:
        engine.dispose()


def _backup(
    env_file: Path, root: Path, keep: int, database_url: str,
) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env.update({
        "RADIO_ENV_FILE": str(env_file),
        "DATABASE_URL": database_url,
        "BACKUP_ROOT": str(root),
        "BACKUP_KEEP": str(keep),
        "RADIO_HTPASSWD_FILE": str(env_file.parent / "htpasswd"),
        "RADIO_PYTHON": sys.executable,
    })
    return subprocess.run(
        ["bash", str(ROOT / "deploy" / "backup.sh")],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=60,
    )


def _mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


def test_T070_backup_contents_permissions_and_rotation(tmp_path: Path) -> None:
    raw = os.environ.get("TEST_DATABASE_URL")
    if not raw:
        pytest.skip("TEST_DATABASE_URL not set (needs real PostgreSQL)")
    src = make_url(raw)
    name = "rt_bak_" + uuid.uuid4().hex[:12]
    url = src.set(database=name).render_as_string(hide_password=False)
    env_file = tmp_path / "env"
    env_file.write_text(
        f"DATABASE_URL={url}\nADMIN_PASSWORD={SECRET}\nBACKUP_NOTE=ok\n",
        encoding="utf-8",
    )
    htpasswd = tmp_path / "htpasswd"
    htpasswd.write_text("ops:$apr1$examplehash\n", encoding="utf-8")
    root = tmp_path / "radio-timeline"
    outside = tmp_path / "radio-timeline-pre-tk5x-manual"
    outside.mkdir()
    (outside / "keep.txt").write_text("manual\n", encoding="utf-8")
    root.mkdir()
    (root / "notes").mkdir()
    (root / "notes" / "leave.txt").write_text("leave\n", encoding="utf-8")
    (root / "radio-timeline-pre-tk5x-inside").mkdir()
    (root / "20200101T000000Z").mkdir()
    (root / "20200101T000001Z").mkdir()
    partial = root / ".partial-20200101T000003Z"
    partial.mkdir()
    (partial / "half.txt").write_text("nope\n", encoding="utf-8")
    link_target = tmp_path / "linked-target"
    link_target.mkdir()
    (link_target / "safe.txt").write_text("safe\n", encoding="utf-8")
    (root / "20200102T000000Z").symlink_to(link_target, target_is_directory=True)
    _createdb(name, src.username or "radio")
    try:
        _alembic(url)
        _seed(url)
        first = _backup(env_file, root, 2, url)
        assert first.returncode == 0, first.stderr
        assert SECRET not in first.stdout + first.stderr
        assert "backup.ok:" in first.stdout
        stamps = sorted(
            item.name for item in root.iterdir()
            if item.is_dir() and not item.is_symlink() and item.name[:1].isdigit()
        )
        assert "20200101T000000Z" not in stamps
        assert "20200101T000001Z" in stamps
        assert not partial.exists()
        newest = root / stamps[-1]
        assert _mode(newest) == 0o700
        dump = newest / "db.dump"
        transcript = newest / "transcripts.jsonl"
        manifest_path = newest / "manifest.json"
        assert dump.read_bytes().startswith(b"PGDMP")
        assert _mode(dump) == 0o600
        assert _mode(transcript) == 0o600
        assert _mode(manifest_path) == 0o600
        assert _mode(newest / "config") == 0o700
        assert _mode(newest / "config" / "env") == 0o600
        assert _mode(newest / "config" / "htpasswd") == 0o600
        line = json.loads(transcript.read_text(encoding="utf-8").splitlines()[0])
        assert line["channel_key"] == "bak53"
        assert line["started_at"] == "2026-01-15T08:00:00Z"
        assert line["full_text"] == "塔臺測試備份"
        assert [item["text"] for item in line["segments"]] == ["塔臺", "測試備份"]
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        raw_manifest = manifest_path.read_text(encoding="utf-8")
        assert SECRET not in raw_manifest
        assert "apr1" not in raw_manifest
        assert manifest["version"] == (ROOT / "VERSION").read_text(encoding="utf-8").strip()
        assert manifest["alembic_revision"] == "0004"
        assert manifest["counts"]["recordings"] == 1
        assert manifest["counts"]["transcription_segments"] == 2
        assert manifest["created_at"].endswith("Z")
        expected = hashlib.sha256(dump.read_bytes()).hexdigest()
        assert manifest["files"]["db.dump"]["sha256"] == expected
        assert (root / "notes" / "leave.txt").read_text(encoding="utf-8") == "leave\n"
        assert (root / "radio-timeline-pre-tk5x-inside").is_dir()
        assert (outside / "keep.txt").read_text(encoding="utf-8") == "manual\n"
        assert (link_target / "safe.txt").read_text(encoding="utf-8") == "safe\n"
        assert (root / "20200102T000000Z").is_symlink()
    finally:
        _dropdb(name)


def test_T072_unwritable_destination_keeps_old_backups(tmp_path: Path) -> None:
    root = tmp_path / "radio-timeline"
    old = root / "20200101T000000Z"
    old.mkdir(parents=True)
    (old / "db.dump").write_bytes(b"PGDMP-old")
    outside = tmp_path / "radio-timeline-pre-tk5x-manual"
    outside.mkdir()
    (outside / "keep.txt").write_text("manual\n", encoding="utf-8")
    root.chmod(0o555)
    env_file = tmp_path / "env"
    env_file.write_text("DATABASE_URL=postgresql://radio:x@127.0.0.1/none\n", encoding="utf-8")
    try:
        proc = _backup(env_file, root, 1, "postgresql://radio:x@127.0.0.1/none")
    finally:
        root.chmod(0o700)
    text = proc.stdout + proc.stderr
    assert proc.returncode != 0
    assert "backup.failed:" in proc.stderr
    assert (old / "db.dump").read_bytes() == b"PGDMP-old"
    assert (outside / "keep.txt").read_text(encoding="utf-8") == "manual\n"
    assert "x@" not in text


def test_T072_alert_failure_does_not_change_exit(monkeypatch) -> None:
    from deploy import backup_run

    def boom(*_args, **_kwargs):
        raise RuntimeError("token super-secret-token")

    monkeypatch.setattr("api.app.alerts.notify_failure", boom)
    with pytest.raises(SystemExit) as caught:
        backup_run.fail("目的地不可寫")
    assert caught.value.code == 1


def test_backup_sh_prefers_current_venv(tmp_path: Path) -> None:
    app = tmp_path / "opt"
    python = app / "current" / ".venv" / "bin" / "python"
    python.parent.mkdir(parents=True)
    python.write_text("#!/bin/sh\necho CURRENT_PY\n", encoding="utf-8")
    python.chmod(0o755)
    chosen = tmp_path / "chosen-python"
    chosen.write_text("#!/bin/sh\necho CHOSEN\n", encoding="utf-8")
    chosen.chmod(0o755)
    env = os.environ.copy()
    env.pop("RADIO_PYTHON", None)
    env["RADIO_APP_ROOT"] = str(app)
    env["RADIO_ENV_FILE"] = str(tmp_path / "missing-env")
    proc = subprocess.run(
        ["bash", str(ROOT / "deploy" / "backup.sh")],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=30,
    )
    assert proc.stdout.strip() == "CURRENT_PY", proc.stderr
    assert proc.returncode == 0
    env["RADIO_PYTHON"] = str(chosen)
    explicit = subprocess.run(
        ["bash", str(ROOT / "deploy" / "backup.sh")],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=30,
    )
    assert explicit.stdout.strip() == "CHOSEN", explicit.stderr
    assert explicit.returncode == 0
