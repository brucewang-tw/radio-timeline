"""還原：校驗失敗不停服務；已有資料沒有 --force 就拒絕；空庫可從備份還原。"""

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
SECRET = "RestoreSecretValue99"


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


def _alembic(url: str) -> None:
    env = os.environ.copy()
    env["DATABASE_URL"] = url
    proc = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=90,
    )
    assert proc.returncode == 0, proc.stderr


def _seed(url: str, storage: Path) -> None:
    engine = create_engine(url)
    channel_id = uuid.uuid4()
    missing_id = uuid.uuid4()
    present_id = uuid.uuid4()
    transcription_id = uuid.uuid4()
    (storage / "present").mkdir(parents=True)
    (storage / "present" / "b.mp3").write_bytes(b"present-audio")
    try:
        with engine.begin() as conn:
            conn.execute(text(
                "INSERT INTO channels (id, channel_key, name) VALUES (:id, 'rst54', '還原測試')"
            ), {"id": channel_id})
            for rid, key, digest in (
                (missing_id, "missing/a.mp3", "b" * 64),
                (present_id, "present/b.mp3", "c" * 64),
            ):
                conn.execute(text(
                    """
                    INSERT INTO recordings (
                        id, channel_id, source_path, file_size, file_mtime, content_hash,
                        storage_key, started_at, ended_at, duration_ms, status, audio_present
                    ) VALUES (
                        :id, :cid, :source, 4, '2026-02-01T00:00:00Z', :digest,
                        :key, :started, '2026-02-01T00:00:02Z', 2000, 'ready', true
                    )
                    """
                ), {
                    "id": rid, "cid": channel_id, "source": f"demo/{key}",
                    "digest": digest, "key": key,
                    "started": "2026-02-01T00:00:00Z" if rid == missing_id
                    else "2026-02-01T00:05:00Z",
                })
            conn.execute(text(
                """
                INSERT INTO transcriptions (id, recording_id, status, full_text)
                VALUES (:id, :rid, 'completed', '還原逐字稿')
                """
            ), {"id": transcription_id, "rid": missing_id})
            conn.execute(text(
                """
                INSERT INTO transcription_segments
                    (transcription_id, sequence, start_ms, end_ms, text)
                VALUES (:tid, 0, 0, 1000, '還原')
                """
            ), {"tid": transcription_id})
    finally:
        engine.dispose()


def _wipe(url: str) -> None:
    engine = create_engine(url)
    try:
        with engine.begin() as conn:
            for table in (
                "transcription_segments", "transcriptions", "recordings",
                "import_jobs", "channels", "audit_log",
            ):
                conn.execute(text(f"DELETE FROM {table}"))
    finally:
        engine.dispose()


def _env(base: dict[str, str]) -> dict[str, str]:
    env = os.environ.copy()
    env.update(base)
    env["PYTHONPATH"] = str(ROOT)
    env["RADIO_PYTHON"] = sys.executable
    return env


def _run(script: str, args: list[str], env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(ROOT / "deploy" / script), *args],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=90,
    )


def test_restore_roundtrip_rejects_bad_manifest_and_live_data(tmp_path: Path) -> None:
    raw = os.environ.get("TEST_DATABASE_URL")
    if not raw:
        pytest.skip("TEST_DATABASE_URL not set (needs real PostgreSQL)")
    src = make_url(raw)
    name = "rt_rst_" + uuid.uuid4().hex[:12]
    url = src.set(database=name).render_as_string(hide_password=False)
    storage = tmp_path / "audio"
    backup_root = tmp_path / "backups"
    env_file = tmp_path / "env"
    env_file.write_text(
        f"DATABASE_URL={url}\nADMIN_PASSWORD={SECRET}\n"
        f"STORAGE_ROOT={storage}\nBACKUP_ROOT={backup_root}\nBACKUP_KEEP=14\n",
        encoding="utf-8",
    )
    log = tmp_path / "systemctl.log"
    fake = tmp_path / "systemctl"
    fake.write_text(
        "#!/bin/sh\necho \"$@\" >> \"$RADIO_SYSTEMCTL_LOG\"\nexit 0\n",
        encoding="utf-8",
    )
    fake.chmod(0o755)
    common = {
        "RADIO_ENV_FILE": str(env_file),
        "DATABASE_URL": url,
        "STORAGE_ROOT": str(storage),
        "BACKUP_ROOT": str(backup_root),
        "BACKUP_KEEP": "14",
        "RADIO_HTPASSWD_FILE": str(tmp_path / "absent-htpasswd"),
        "RADIO_SYSTEMCTL": str(fake),
        "RADIO_SYSTEMCTL_LOG": str(log),
        "RADIO_RESTORE_HEALTH_CMD": "true",
    }
    _createdb(name, src.username or "radio")
    try:
        _alembic(url)
        _seed(url, storage)
        saved = _run("backup.sh", [], _env(common))
        assert saved.returncode == 0, saved.stderr
        assert SECRET not in saved.stdout + saved.stderr
        backups = [
            item for item in backup_root.iterdir()
            if item.is_dir() and not item.name.startswith(".")
        ]
        assert len(backups) == 1
        good = backups[0]

        log.write_text("", encoding="utf-8")
        blocked = _run("restore.sh", ["--from", str(good)], _env(common))
        assert blocked.returncode != 0, blocked.stdout
        assert "尚未停服務" in blocked.stderr
        assert "--force" in blocked.stderr
        assert SECRET not in blocked.stdout + blocked.stderr
        assert log.read_text(encoding="utf-8") == ""
        engine = create_engine(url)
        try:
            with engine.connect() as conn:
                left = conn.execute(text("SELECT count(*) FROM recordings")).scalar_one()
        finally:
            engine.dispose()
        assert left == 2

        broken = tmp_path / "broken"
        subprocess.run(["cp", "-a", str(good), str(broken)], check=True)
        dump = broken / "db.dump"
        dump.write_bytes(dump.read_bytes() + b"x")
        log.write_text("", encoding="utf-8")
        bad = _run("restore.sh", ["--from", str(broken), "--force"], _env(common))
        assert bad.returncode != 0
        assert "校驗失敗" in bad.stderr
        assert "尚未停服務" in bad.stderr
        assert SECRET not in bad.stdout + bad.stderr
        assert "stop" not in log.read_text(encoding="utf-8")

        marker = "KEEP-THIS-CONFIG"
        env_file.write_text(env_file.read_text(encoding="utf-8") + f"MARKER={marker}\n",
                            encoding="utf-8")
        _wipe(url)
        log.write_text("", encoding="utf-8")
        restored = _run("restore.sh", ["--from", str(good)], _env(common))
        output = restored.stdout + restored.stderr
        assert restored.returncode == 0, output
        assert SECRET not in output
        assert marker in env_file.read_text(encoding="utf-8")
        assert "stop" in log.read_text(encoding="utf-8")
        assert "start" in log.read_text(encoding="utf-8")
        engine = create_engine(url)
        try:
            with engine.connect() as conn:
                flags = dict(conn.execute(text(
                    "SELECT storage_key, audio_present FROM recordings ORDER BY storage_key"
                )).all())
                audits = conn.execute(text(
                    "SELECT count(*) FROM audit_log WHERE action = 'recording.audio_missing'"
                )).scalar_one()
                summary = conn.execute(text(
                    """
                    SELECT summary FROM audit_log
                    WHERE action = 'recording.audio_missing'
                    """
                )).scalar_one()
        finally:
            engine.dispose()
        assert flags["missing/a.mp3"] is False
        assert flags["present/b.mp3"] is True
        assert audits == 1
        assert summary["count"] == 1

        env_file.write_text(f"MARKER={marker}\nDATABASE_URL={url}\n", encoding="utf-8")
        forced = _run(
            "restore.sh",
            ["--from", str(good), "--force", "--with-config"],
            _env(common),
        )
        assert forced.returncode == 0, forced.stderr
        assert SECRET not in forced.stdout + forced.stderr
        replaced = env_file.read_text(encoding="utf-8")
        assert marker not in replaced
        assert f"ADMIN_PASSWORD={SECRET}" in replaced
        assert stat.S_IMODE(env_file.stat().st_mode) == 0o600
    finally:
        _dropdb(name)


def test_restore_sh_prefers_current_venv(tmp_path: Path) -> None:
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
        ["bash", str(ROOT / "deploy" / "restore.sh"), "--from", str(tmp_path / "none")],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=30,
    )
    assert proc.stdout.strip() == "CURRENT_PY", proc.stderr
    assert proc.returncode == 0
    env["RADIO_PYTHON"] = str(chosen)
    explicit = subprocess.run(
        ["bash", str(ROOT / "deploy" / "restore.sh"), "--from", str(tmp_path / "none")],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=30,
    )
    assert explicit.stdout.strip() == "CHOSEN", explicit.stderr
    assert explicit.returncode == 0
