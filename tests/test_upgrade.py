"""T-069：升級先備份；成功保留資料；health 失敗則退回舊版與原 revision。"""

import importlib.util
import os
import shutil
import stat
import subprocess
import sys
import uuid
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parents[1]
SECRET = "UpgradeSecretValue99"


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


def _alembic(url: str, *args: str) -> None:
    env = os.environ.copy()
    env["DATABASE_URL"] = url
    env["PYTHONPATH"] = str(ROOT)
    proc = subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=90,
    )
    assert proc.returncode == 0, proc.stderr


def _revision(url: str) -> str:
    engine = create_engine(url)
    try:
        with engine.connect() as conn:
            return conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
    finally:
        engine.dispose()


def _has_is_test(url: str) -> bool:
    engine = create_engine(url)
    try:
        with engine.connect() as conn:
            found = conn.execute(text(
                """
                SELECT 1 FROM information_schema.columns
                WHERE table_name = 'channels' AND column_name = 'is_test'
                """
            )).first()
    finally:
        engine.dispose()
    return found is not None


def _channel_count(url: str) -> int:
    engine = create_engine(url)
    try:
        with engine.connect() as conn:
            return int(conn.execute(text(
                "SELECT count(*) FROM channels WHERE channel_key = 'up55'"
            )).scalar_one())
    finally:
        engine.dispose()


def _insert_channel(url: str) -> None:
    engine = create_engine(url)
    try:
        with engine.begin() as conn:
            conn.execute(text(
                "INSERT INTO channels (id, channel_key, name) VALUES (:id, 'up55', '升級測試')"
            ), {"id": uuid.uuid4()})
    finally:
        engine.dispose()


def _tarball(path: Path, version: str = "0.9.0") -> None:
    stage_root = path.parent / f"stage-{uuid.uuid4().hex[:6]}"
    stage = stage_root / f"radio-timeline-{version}"
    stage.mkdir(parents=True)
    (stage / "VERSION").write_text(version + "\n", encoding="utf-8")
    shutil.copy(ROOT / "alembic.ini", stage / "alembic.ini")
    shutil.copytree(
        ROOT / "migrations", stage / "migrations", ignore=shutil.ignore_patterns("__pycache__"),
    )
    shutil.copytree(ROOT / "api", stage / "api", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(
        ROOT / "deploy", stage / "deploy", ignore=shutil.ignore_patterns("__pycache__"),
    )
    with tarfile_open(path) as tar:
        tar.add(stage, arcname=stage.name)
    shutil.rmtree(stage_root)


def tarfile_open(path: Path):
    import tarfile
    return tarfile.open(path, "w:gz")


def _layout(tmp: Path) -> tuple[Path, Path]:
    app = tmp / "opt" / "radio-timeline"
    current = app / "releases" / "0.9.0"
    current.mkdir(parents=True)
    (current / "KEEP").write_text("old\n", encoding="utf-8")
    (current / "VERSION").write_text("0.9.0\n", encoding="utf-8")
    (app / "current").symlink_to(current)
    for name, mtime in (("junk-old", 1), ("junk-mid", 2), ("junk-new", 3)):
        directory = app / "releases" / name
        directory.mkdir()
        os.utime(directory, (mtime, mtime))
    return app, current


def _base_env(url: str, tmp: Path, app: Path, health: str) -> dict[str, str]:
    model = tmp / "model"
    model.mkdir()
    (model / "model.bin").write_bytes(b"weights")
    log = tmp / "systemctl.log"
    fake = tmp / "systemctl"
    fake.write_text(
        "#!/bin/sh\necho \"$@\" >> \"$RADIO_SYSTEMCTL_LOG\"\nexit 0\n",
        encoding="utf-8",
    )
    fake.chmod(0o755)
    env_file = tmp / "env"
    env_file.write_text(
        f"DATABASE_URL={url}\nADMIN_PASSWORD={SECRET}\nRADIO_MODE=test\n"
        f"TRANSCRIBE_MODEL_PATH={model}\nBACKUP_ROOT={tmp / 'backups'}\n"
        f"EVAL_ROOT={tmp / 'eval'}\n",
        encoding="utf-8",
    )
    env_file.chmod(0o600)
    env = os.environ.copy()
    env.update({
        "RADIO_ENV_FILE": str(env_file),
        "DATABASE_URL": url,
        "RADIO_MODE": "test",
        "ADMIN_PASSWORD": SECRET,
        "TRANSCRIBE_MODEL_PATH": str(model),
        "BACKUP_ROOT": str(tmp / "backups"),
        "BACKUP_KEEP": "14",
        "RADIO_APP_ROOT": str(app),
        "RADIO_PYTHON": sys.executable,
        "RADIO_SYSTEMCTL": str(fake),
        "RADIO_SYSTEMCTL_LOG": str(log),
        "RADIO_UPGRADE_SYNC_CMD": "true",
        "RADIO_UPGRADE_SKIP_WEB": "1",
        "RADIO_UPGRADE_HEALTH_CMD": health,
        "RADIO_UPGRADE_STT_CMD": "true",
        "RADIO_MODEL_DOWNLOAD": "offline",
        "EVAL_ROOT": str(tmp / "eval"),
    })
    return env


def _upgrade(tarball: Path, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(ROOT / "deploy" / "upgrade.sh"), str(tarball)],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=120,
    )


def test_T069_success_keeps_data_and_old_release(tmp_path: Path) -> None:
    raw = os.environ.get("TEST_DATABASE_URL")
    if not raw:
        pytest.skip("TEST_DATABASE_URL not set (needs real PostgreSQL)")
    src = make_url(raw)
    name = "rt_up_" + uuid.uuid4().hex[:12]
    url = src.set(database=name).render_as_string(hide_password=False)
    app, old = _layout(tmp_path)
    tarball = tmp_path / "radio-timeline-0.9.0.tar.gz"
    _tarball(tarball)
    env = _base_env(url, tmp_path, app, "true")
    _createdb(name, src.username or "radio")
    try:
        _alembic(url, "upgrade", "0001")
        _insert_channel(url)
        proc = _upgrade(tarball, env)
        output = proc.stdout + proc.stderr
        assert proc.returncode == 0, output
        assert SECRET not in output
        assert "upgrade.backup:" in proc.stdout
        assert "upgrade.ok:" in proc.stdout
        assert _revision(url) == "0004"
        assert _channel_count(url) == 1
        assert _has_is_test(url)
        target = (app / "current").resolve()
        assert target != old.resolve()
        assert target.name.startswith("0.9.0-")
        assert stat.S_IMODE(target.stat().st_mode) & 0o005 == 0o005
        assert stat.S_IMODE(Path(env["RADIO_ENV_FILE"]).stat().st_mode) == 0o600
        assert (old / "KEEP").read_text(encoding="utf-8") == "old\n"
        assert (app / "releases" / "junk-new").is_dir()
        assert not (app / "releases" / "junk-old").exists()
        assert not (app / "releases" / "junk-mid").exists()
        saved = Path(env["RADIO_ENV_FILE"]).read_text(encoding="utf-8")
        assert f"ADMIN_PASSWORD={SECRET}" in saved
        assert "BACKUP_KEEP=14" in saved
        backup_line = next(
            line for line in proc.stdout.splitlines() if line.startswith("upgrade.backup:")
        )
        assert Path(backup_line.split(": ", 1)[1]).is_dir()
    finally:
        _dropdb(name)


def test_T069_health_failure_rolls_back(tmp_path: Path) -> None:
    raw = os.environ.get("TEST_DATABASE_URL")
    if not raw:
        pytest.skip("TEST_DATABASE_URL not set (needs real PostgreSQL)")
    src = make_url(raw)
    name = "rt_upf_" + uuid.uuid4().hex[:12]
    url = src.set(database=name).render_as_string(hide_password=False)
    app, old = _layout(tmp_path)
    tarball = tmp_path / "radio-timeline-0.9.0.tar.gz"
    _tarball(tarball)
    env = _base_env(url, tmp_path, app, "false")
    _createdb(name, src.username or "radio")
    try:
        _alembic(url, "upgrade", "0001")
        _insert_channel(url)
        proc = _upgrade(tarball, env)
        output = proc.stdout + proc.stderr
        assert proc.returncode != 0, output
        assert "upgrade.failed:" in proc.stderr
        assert "已退回 0001" in proc.stdout
        assert SECRET not in output
        assert _revision(url) == "0001"
        assert _channel_count(url) == 1
        assert not _has_is_test(url)
        assert (app / "current").resolve() == old.resolve()
        assert (old / "KEEP").read_text(encoding="utf-8") == "old\n"
        assert "restart" in Path(env["RADIO_SYSTEMCTL_LOG"]).read_text(encoding="utf-8")
    finally:
        _dropdb(name)


def test_prod_weak_password_stops_before_upgrade(tmp_path: Path) -> None:
    env_file = tmp_path / "env"
    env_file.write_text(
        "DATABASE_URL=postgresql://radio:radio@127.0.0.1/none\n"
        "ADMIN_USER=admin\nADMIN_PASSWORD=admin\nRADIO_MODE=prod\n",
        encoding="utf-8",
    )
    dummy = tmp_path / "radio.tar.gz"
    dummy.write_bytes(b"not-a-tar")
    app = tmp_path / "opt"
    env = os.environ.copy()
    env.update({
        "RADIO_ENV_FILE": str(env_file),
        "RADIO_APP_ROOT": str(app),
        "RADIO_PYTHON": sys.executable,
        "RADIO_MODE": "prod",
    })
    proc = subprocess.run(
        ["bash", str(ROOT / "deploy" / "upgrade.sh"), str(dummy)],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=30,
    )
    text = proc.stdout + proc.stderr
    assert proc.returncode == 3, text
    assert "正式模式拒絕安裝" in proc.stderr
    assert "admin" not in text
    assert not app.exists()


def _upgrade_mod():
    spec = importlib.util.spec_from_file_location(
        "upgrade_run_under_test", ROOT / "deploy" / "upgrade_run.py",
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_ensure_eval_dir_creates_mode_750_and_keeps_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    module = _upgrade_mod()
    target = tmp_path / "nested" / "eval"
    module.ensure_eval_dir(target)
    assert target.is_dir()
    assert stat.S_IMODE(target.stat().st_mode) == 0o750
    marker = target / "kept.mp3"
    marker.write_bytes(b"keep-me")
    target.chmod(0o755)
    module.ensure_eval_dir(target)
    assert marker.read_bytes() == b"keep-me"
    assert list(target.iterdir()) == [marker]
    assert stat.S_IMODE(target.stat().st_mode) == 0o750
    env_file = tmp_path / "env"
    monkeypatch.delenv("EVAL_ROOT", raising=False)
    env_file.write_text("EVAL_ROOT=\nRADIO_MODE=test\n", encoding="utf-8")
    assert module.configured_eval_root(env_file) == Path("/var/lib/radio-timeline/eval")
    env_file.write_text(f"EVAL_ROOT={target}\n", encoding="utf-8")
    assert module.configured_eval_root(env_file) == target


def test_health_polls_until_ready(monkeypatch: pytest.MonkeyPatch) -> None:
    module = _upgrade_mod()
    calls = {"n": 0}

    def fake_run(cmd, **_kwargs):
        calls["n"] += 1
        code = 0 if calls["n"] >= 3 else 1
        return subprocess.CompletedProcess(cmd, code)

    monkeypatch.delenv("RADIO_UPGRADE_HEALTH_CMD", raising=False)
    monkeypatch.setenv("RADIO_UPGRADE_HEALTH_WAIT", "5")
    monkeypatch.setenv("RADIO_UPGRADE_HEALTH_INTERVAL", "0")
    monkeypatch.setattr(module.subprocess, "run", fake_run)
    assert module.health_ok() is True
    assert calls["n"] == 3


def test_health_gives_up_after_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    module = _upgrade_mod()

    def fake_run(cmd, **_kwargs):
        return subprocess.CompletedProcess(cmd, 1)

    monkeypatch.delenv("RADIO_UPGRADE_HEALTH_CMD", raising=False)
    monkeypatch.setenv("RADIO_UPGRADE_HEALTH_WAIT", "0")
    monkeypatch.setattr(module.subprocess, "run", fake_run)
    assert module.health_ok() is False


def test_web_reuses_matching_node_modules(tmp_path: Path) -> None:
    module = _upgrade_mod()
    previous = tmp_path / "old"
    release = tmp_path / "new"
    lock = b'{"lock":1}\n'
    for tree in (previous, release):
        web = tree / "web"
        (web / ".next").mkdir(parents=True)
        (web / ".next" / "radio-release").write_text("0.9.0\n", encoding="utf-8")
        (web / "package-lock.json").write_bytes(lock)
        (tree / "VERSION").write_text("0.9.0\n", encoding="utf-8")
    prev_next = previous / "web" / "node_modules" / ".bin" / "next"
    prev_next.parent.mkdir(parents=True)
    prev_next.write_text("#!/bin/sh\n", encoding="utf-8")
    os.environ.pop("RADIO_UPGRADE_SKIP_WEB", None)
    assert module.web_action(release, previous) == "reuse"
    module.prepare_web(release, previous)
    assert (release / "web" / "node_modules" / ".bin" / "next").is_file()


def test_web_without_build_plans_full_install(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    module = _upgrade_mod()
    release = tmp_path / "new"
    (release / "web").mkdir(parents=True)
    (release / "VERSION").write_text("0.9.0\n", encoding="utf-8")
    monkeypatch.delenv("RADIO_UPGRADE_SKIP_WEB", raising=False)
    assert module.web_action(release, None) == "ci-build"


def test_upgrade_sh_prefers_current_venv(tmp_path: Path) -> None:
    app = tmp_path / "opt"
    python = app / "current" / ".venv" / "bin" / "python"
    python.parent.mkdir(parents=True)
    python.write_text(
        "#!/bin/sh\n"
        "if [ \"$RADIO_PYTHON\" = \"$0\" ]; then echo EXPORTED; else echo MISSING; fi\n",
        encoding="utf-8",
    )
    python.chmod(0o755)
    env = os.environ.copy()
    env.pop("RADIO_PYTHON", None)
    env["RADIO_APP_ROOT"] = str(app)
    env["RADIO_ENV_FILE"] = str(tmp_path / "missing-env")
    proc = subprocess.run(
        ["bash", str(ROOT / "deploy" / "upgrade.sh"), str(tmp_path / "missing.tar.gz")],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=30,
    )
    assert proc.stdout.strip() == "EXPORTED"
    assert proc.returncode == 0
