"""升級到一個發行包。先備份，失敗時退回升級前的資料庫版本與 current。

TK-56 告警掛點是 upgrade.failed（stderr／journald 與告警管道）。不印密碼或連線字串。
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tarfile
import time
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import create_engine, text

ROOT = Path(__file__).resolve().parents[1]
SERVICES = ("radio-api", "radio-worker", "radio-web")
ENV_DEFAULTS = (
    ("IMPORT_ALLOWED_BASES", "/audio"),
    ("EVAL_ROOT", "/var/lib/radio-timeline/eval"),
    ("RADIO_MODE", "test"),
    ("MODEL_DIR", "/var/lib/radio-timeline/models"),
    ("TRANSCRIBE_MODEL_PATH", ""),
    ("TRANSCRIBE_CONCURRENCY", "1"),
    ("TRANSCRIBE_MODEL", "small"),
    ("TRANSCRIBE_ENGINE", "faster_whisper"),
    ("HF_HOME", "/var/lib/radio-timeline/hf"),
    ("TLS_MODE", "none"),
    ("TLS_CERT_PATH", "/etc/radio-timeline/tls/radio-timeline.crt"),
    ("TLS_KEY_PATH", "/etc/radio-timeline/tls/radio-timeline.key"),
    ("TLS_DOMAIN", "radio-timeline"),
    ("BACKUP_ROOT", "/var/backups/radio-timeline"),
    ("BACKUP_KEEP", "14"),
    ("ALERT_CHANNELS", "log"),
    ("ALERT_TELEGRAM_BOT_TOKEN", ""),
    ("ALERT_TELEGRAM_CHAT_ID", ""),
    ("ALERT_SMTP_HOST", ""),
    ("ALERT_SMTP_PORT", "587"),
    ("ALERT_SMTP_USER", ""),
    ("ALERT_SMTP_PASSWORD", ""),
    ("ALERT_EMAIL_TO", ""),
    ("ALERT_WEBHOOK_URL", ""),
    ("ALERT_REPEAT_MINUTES", "60"),
    ("STALE_IMPORT_MINUTES", "120"),
    ("BACKLOG_ALERT_MINUTES", "60"),
)


class UpgradeError(Exception):
    def __init__(self, reason: str, *, rollback: bool) -> None:
        super().__init__(reason)
        self.reason = reason
        self.rollback = rollback


def log_failure(reason: str) -> None:
    """TK-56：upgrade.failed。reason 不得含密碼或連線字串。"""
    message = f"upgrade.failed: {reason}"
    print(message, file=sys.stderr)
    subprocess.run(
        ["logger", "-t", "radio-upgrade", message],
        check=False,
        capture_output=True,
    )
    try:
        from api.app.alerts import notify_failure

        notify_failure("upgrade.failed", "error", f"升級失敗：{reason}")
    except Exception:
        pass


def systemctl(*args: str) -> None:
    binary = os.environ.get("RADIO_SYSTEMCTL", "systemctl").split()
    subprocess.run([*binary, *args], check=False, capture_output=True)


def database_url() -> str:
    url = os.environ.get("DATABASE_URL", "").strip()
    if not url:
        raise UpgradeError("缺少 DATABASE_URL", rollback=False)
    return url


def revision_of(url: str) -> str:
    engine = create_engine(url)
    try:
        with engine.connect() as conn:
            rows = conn.execute(text(
                "SELECT version_num FROM alembic_version ORDER BY version_num"
            )).scalars().all()
    finally:
        engine.dispose()
    if not rows:
        raise UpgradeError("讀不到 Alembic revision", rollback=False)
    return rows[0] if len(rows) == 1 else ",".join(rows)


def security_check(env_file: Path) -> None:
    proc = subprocess.run(
        [sys.executable, str(ROOT / "deploy" / "security_check.py"), "--env-file", str(env_file)],
        check=False,
        capture_output=True,
        text=True,
    )
    if proc.stderr:
        print(proc.stderr, file=sys.stderr, end="" if proc.stderr.endswith("\n") else "\n")
    if proc.returncode != 0:
        raise SystemExit(proc.returncode)


def run_backup() -> Path:
    proc = subprocess.run(
        ["bash", str(ROOT / "deploy" / "backup.sh")],
        check=False,
        capture_output=True,
        text=True,
        cwd=ROOT,
    )
    if proc.stdout:
        print(proc.stdout, end="" if proc.stdout.endswith("\n") else "\n")
    if proc.returncode != 0:
        if proc.stderr:
            print(proc.stderr, file=sys.stderr, end="" if proc.stderr.endswith("\n") else "\n")
        raise UpgradeError("升級前備份失敗", rollback=False)
    name = ""
    for line in proc.stdout.splitlines():
        if line.startswith("backup.ok:"):
            name = line.split(":", 1)[1].strip()
    root = Path(os.environ.get("BACKUP_ROOT", "/var/backups/radio-timeline"))
    if not name or not (root / name).is_dir():
        raise UpgradeError("升級前備份失敗", rollback=False)
    return root / name


def extract_release(tarball: Path, dest: Path) -> tuple[Path, str]:
    dest.mkdir(parents=True)
    with tarfile.open(tarball) as archive:
        base = dest.resolve()
        for member in archive.getmembers():
            target = (dest / member.name).resolve()
            if target != base and base not in target.parents:
                raise UpgradeError("發行包路徑越界", rollback=False)
        archive.extractall(dest, filter="data")
    versions = list(dest.rglob("VERSION"))
    if not versions:
        raise UpgradeError("發行包沒有 VERSION", rollback=False)
    release = versions[0].parent
    version = versions[0].read_text(encoding="utf-8").strip()
    if not version:
        raise UpgradeError("VERSION 是空的", rollback=False)
    return release, version


def release_dir_name(version: str, releases: Path) -> str:
    plain = releases / version
    if not plain.exists():
        return version
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    name = f"{version}-{stamp}"
    if (releases / name).exists():
        name = f"{version}-{stamp}-{os.getpid()}"
    return name


def fill_missing_env(release: Path, env_file: Path) -> None:
    script = release / "deploy" / "model_setup.py"
    if not script.is_file():
        script = ROOT / "deploy" / "model_setup.py"
    args = [sys.executable, str(script), "upsert-env", "--file", str(env_file)]
    for key, value in ENV_DEFAULTS:
        args.extend(["--set", f"{key}={value}"])
    proc = subprocess.run(args, check=False, capture_output=True, text=True)
    if proc.returncode != 0:
        raise UpgradeError("補環境檔缺鍵失敗", rollback=True)


def sync_release(release: Path) -> None:
    custom = os.environ.get("RADIO_UPGRADE_SYNC_CMD", "").strip()
    if custom:
        proc = subprocess.run(custom, shell=True, cwd=release, check=False)
        if proc.returncode != 0:
            raise UpgradeError("uv sync 失敗", rollback=True)
        return
    venv = release / ".venv"
    if not (venv / "bin" / "python").is_file():
        proc = subprocess.run([sys.executable, "-m", "venv", str(venv)], cwd=release, check=False)
        if proc.returncode != 0:
            raise UpgradeError("uv sync 失敗", rollback=True)
    uv_bin = venv / "bin" / "uv"
    if not uv_bin.is_file():
        proc = subprocess.run(
            [str(venv / "bin" / "python"), "-m", "pip", "install", "-q", "uv"],
            cwd=release,
            check=False,
        )
        if proc.returncode != 0:
            raise UpgradeError("uv sync 失敗", rollback=True)
    env = os.environ.copy()
    env["UV_PROJECT_ENVIRONMENT"] = str(venv)
    proc = subprocess.run(
        [str(uv_bin), "sync", "--frozen", "--no-dev", "--extra", "worker"],
        cwd=release,
        env=env,
        check=False,
    )
    if proc.returncode != 0:
        raise UpgradeError("uv sync 失敗", rollback=True)


def web_action(release: Path, previous: Path | None) -> str:
    """ready／reuse／ci-prod／ci-build／skip。skip 代表沒有 web 或測試要求略過。"""
    if os.environ.get("RADIO_UPGRADE_SKIP_WEB", "").strip() in {"1", "true"}:
        return "skip"
    web = release / "web"
    if not web.is_dir():
        return "skip"
    version = ""
    version_file = release / "VERSION"
    if version_file.is_file():
        version = version_file.read_text(encoding="utf-8").strip()
    marker = web / ".next" / "radio-release"
    built = marker.is_file() and marker.read_text(encoding="utf-8").strip() == version
    next_bin = web / "node_modules" / ".bin" / "next"
    if built and next_bin.is_file():
        return "ready"
    prev_web = previous / "web" if previous is not None else None
    lock = web / "package-lock.json"
    prev_lock = prev_web / "package-lock.json" if prev_web is not None else None
    prev_next = prev_web / "node_modules" / ".bin" / "next" if prev_web is not None else None
    if (
        prev_lock is not None
        and prev_next is not None
        and lock.is_file()
        and prev_lock.is_file()
        and prev_next.is_file()
        and lock.read_bytes() == prev_lock.read_bytes()
    ):
        return "reuse"
    if built:
        return "ci-prod"
    return "ci-build"


def prepare_web(release: Path, previous: Path | None) -> None:
    action = web_action(release, previous)
    if action in {"skip", "ready"}:
        return
    web = release / "web"
    if action == "reuse":
        assert previous is not None
        dest = web / "node_modules"
        if dest.exists():
            shutil.rmtree(dest)
        shutil.copytree(previous / "web" / "node_modules", dest, symlinks=True)
        return
    custom = os.environ.get("RADIO_UPGRADE_WEB_CMD", "").strip()
    if custom:
        proc = subprocess.run(custom, shell=True, cwd=web, check=False)
        if proc.returncode != 0:
            raise UpgradeError("前端安裝失敗", rollback=True)
        return
    if action == "ci-prod":
        proc = subprocess.run(
            ["npm", "ci", "--omit=dev", "--no-audit", "--no-fund"],
            cwd=web,
            check=False,
        )
    else:
        proc = subprocess.run(["npm", "ci", "--no-audit", "--no-fund"], cwd=web, check=False)
        if proc.returncode != 0:
            raise UpgradeError("前端安裝失敗", rollback=True)
        env = os.environ.copy()
        env["API_ORIGIN"] = "http://127.0.0.1:8000"
        proc = subprocess.run(["npm", "run", "build"], cwd=web, env=env, check=False)
    if proc.returncode != 0:
        raise UpgradeError("前端安裝失敗", rollback=True)


def publish_release_permissions(release: Path) -> None:
    """讓 radio 能進入 release、.venv 與 web。不改 BACKUP_ROOT 或環境檔。"""
    proc = subprocess.run(
        ["chmod", "-R", "a+rX,go-w", str(release)],
        check=False,
        capture_output=True,
    )
    if proc.returncode != 0:
        raise UpgradeError("無法開放 release 目錄權限", rollback=True)


def check_model(release: Path) -> None:
    script = release / "deploy" / "model_setup.py"
    model_dir = os.environ.get("MODEL_DIR", "/var/lib/radio-timeline/models")
    model_name = os.environ.get("TRANSCRIBE_MODEL", "small") or "small"
    configured = os.environ.get("TRANSCRIBE_MODEL_PATH", "")
    download = os.environ.get("RADIO_MODEL_DOWNLOAD", "auto")
    proc = subprocess.run(
        [
            sys.executable, str(script), "prepare",
            "--source", str(release),
            "--model-dir", model_dir,
            "--model", model_name,
            "--configured-path", configured,
            "--download", download,
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise UpgradeError("模型檢查失敗", rollback=True)


def alembic(release: Path, *args: str) -> None:
    env = os.environ.copy()
    env["DATABASE_URL"] = database_url()
    env["PYTHONPATH"] = str(release) + (
        os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else ""
    )
    venv_alembic = release / ".venv" / "bin" / "alembic"
    if venv_alembic.is_file():
        cmd = [str(venv_alembic), *args]
    else:
        cmd = [sys.executable, "-m", "alembic", *args]
    proc = subprocess.run(cmd, cwd=release, env=env, check=False, capture_output=True)
    if proc.returncode != 0:
        raise UpgradeError("alembic 失敗", rollback=True)


def _health_limit(name: str, default: float) -> float:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return max(0.0, float(raw))
    except ValueError:
        return default


def probe_health() -> bool:
    for url in ("http://127.0.0.1/api/health", "http://127.0.0.1:8000/api/health"):
        proc = subprocess.run(["curl", "-sf", "-o", "/dev/null", url], check=False)
        if proc.returncode == 0:
            return True
    return False


def health_ok() -> bool:
    """重啟後輪詢 health。RADIO_UPGRADE_HEALTH_CMD 有值時只跑那一次。"""
    custom = os.environ.get("RADIO_UPGRADE_HEALTH_CMD", "").strip()
    if custom:
        return subprocess.run(custom, shell=True, check=False).returncode == 0
    wait = _health_limit("RADIO_UPGRADE_HEALTH_WAIT", 30.0)
    interval = _health_limit("RADIO_UPGRADE_HEALTH_INTERVAL", 1.0)
    deadline = time.monotonic() + wait
    while True:
        if probe_health():
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(interval)


def selftest_ok(release: Path) -> bool:
    custom = os.environ.get("RADIO_UPGRADE_STT_CMD", "").strip()
    if custom:
        return subprocess.run(custom, shell=True, cwd=release, check=False).returncode == 0
    script = release / "deploy" / "selftest_stt.sh"
    proc = subprocess.run(["bash", str(script)], cwd=release, check=False)
    return proc.returncode == 0


def switch_current(app: Path, release: Path) -> None:
    link = app / "current"
    if link.exists() and not link.is_symlink():
        raise UpgradeError("current 不是符號連結，沒有覆蓋", rollback=True)
    app.mkdir(parents=True, exist_ok=True)
    if link.is_symlink() or link.exists():
        link.unlink()
    link.symlink_to(release.resolve())


def restart() -> None:
    systemctl("restart", *SERVICES)


def stop_services() -> None:
    for name in SERVICES:
        systemctl("stop", name)


def configured_eval_root(env_file: Path) -> Path:
    """升級後的 EVAL_ROOT。環境檔優先，空白則用預設，不讀取檔案內容以外的密鑰。"""
    raw = ""
    for line in env_file.read_text(encoding="utf-8").splitlines():
        if line.startswith("EVAL_ROOT="):
            raw = line.split("=", 1)[1].strip()
            break
    if not raw:
        raw = os.environ.get("EVAL_ROOT", "").strip()
    return Path(raw or "/var/lib/radio-timeline/eval")


def ensure_eval_dir(path: Path) -> None:
    """建立 EVAL_ROOT。目錄已在時只調整目錄本身的權限，不刪、不改裡面的檔案。

    與 install.sh 相同：mode 750。以 root 執行且 radio 帳號存在時，擁有者為 radio:radio。
    """
    try:
        path.mkdir(parents=True, exist_ok=True)
        os.chmod(path, 0o750)
    except OSError as exc:
        raise UpgradeError("無法建立 EVAL_ROOT", rollback=False) from exc
    if os.geteuid() != 0:
        return
    import grp
    import pwd

    try:
        uid = pwd.getpwnam("radio").pw_uid
        gid = grp.getgrnam("radio").gr_gid
    except KeyError as exc:
        raise UpgradeError("找不到 radio 帳號，無法設定 EVAL_ROOT", rollback=False) from exc
    try:
        os.chown(path, uid, gid)
    except OSError as exc:
        raise UpgradeError("無法設定 EVAL_ROOT 擁有者", rollback=False) from exc


def prune_releases(releases: Path, keep_names: set[str]) -> None:
    dirs = [item for item in releases.iterdir() if item.is_dir() and not item.is_symlink()]
    dirs.sort(key=lambda item: item.stat().st_mtime, reverse=True)
    kept = set(keep_names)
    for item in dirs:
        if len(kept) >= 3:
            break
        kept.add(item.name)
    for item in dirs:
        if item.name in kept:
            continue
        shutil.rmtree(item)


def maintenance(backup: Path | None, app: Path) -> None:
    stop_services()
    print("升級失敗，資料庫版本無法退回。服務已停止，停在維護狀態。", file=sys.stderr)
    if backup is not None:
        restore = app / "current" / "deploy" / "restore.sh"
        print(f"請用剛才的備份還原：{backup}", file=sys.stderr)
        print(f"sudo bash {restore} --from {backup} --force", file=sys.stderr)
    else:
        print("沒有可用的升級前備份。", file=sys.stderr)


def rollback(
    app: Path, new_release: Path, previous: Path | None, recorded: str, reason: str,
) -> None:
    log_failure(reason)
    try:
        alembic(new_release, "downgrade", recorded)
        if revision_of(database_url()) != recorded:
            raise UpgradeError("downgrade 後版本不對", rollback=False)
    except Exception:
        maintenance(Path(os.environ.get("RADIO_UPGRADE_BACKUP", "")) or None, app)
        raise SystemExit(1) from None
    link = app / "current"
    if previous is not None:
        if link.is_symlink() or link.exists():
            link.unlink()
        link.symlink_to(previous)
    restart()
    print(f"已退回 {recorded}，current 指回舊版。")
    raise SystemExit(1)


def run(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="用發行包升級")
    parser.add_argument("tarball")
    args = parser.parse_args(argv)
    tarball = Path(args.tarball)
    if not tarball.is_file():
        log_failure("找不到發行包")
        raise SystemExit(1)
    app = Path(os.environ.get("RADIO_APP_ROOT", "/opt/radio-timeline"))
    env_file = Path(os.environ.get("RADIO_ENV_FILE", "/etc/radio-timeline/env"))
    if not env_file.is_file():
        log_failure("找不到環境檔")
        raise SystemExit(1)
    security_check(env_file)
    backup = run_backup()
    os.environ["RADIO_UPGRADE_BACKUP"] = str(backup)
    print(f"upgrade.backup: {backup}")
    current = app / "current"
    previous = current.resolve() if current.is_symlink() else None
    stage = Path(os.environ.get("TMPDIR", "/tmp")) / f"radio-upgrade-{os.getpid()}"
    new_release: Path | None = None
    recorded = ""
    try:
        extracted, version = extract_release(tarball, stage)
        releases = app / "releases"
        releases.mkdir(parents=True, exist_ok=True)
        name = release_dir_name(version, releases)
        new_release = releases / name
        if new_release.exists():
            raise UpgradeError("新的 release 目錄已存在", rollback=False)
        shutil.move(str(extracted), new_release)
        if previous is not None and new_release.resolve() == previous.resolve():
            raise UpgradeError("不能覆蓋正在使用的 release", rollback=False)
        fill_missing_env(new_release, env_file)
        ensure_eval_dir(configured_eval_root(env_file))
        recorded = revision_of(database_url())
        sync_release(new_release)
        check_model(new_release)
        prepare_web(new_release, previous)
        publish_release_permissions(new_release)
        alembic(new_release, "upgrade", "head")
        switch_current(app, new_release)
        restart()
        if not health_ok():
            raise UpgradeError("health 沒有通過", rollback=True)
        if not selftest_ok(new_release):
            raise UpgradeError("語音轉文字自檢沒有通過", rollback=True)
    except UpgradeError as exc:
        if exc.rollback and new_release is not None and recorded:
            rollback(app, new_release, previous, recorded, exc.reason)
        log_failure(exc.reason)
        raise SystemExit(1) from None
    except SystemExit:
        raise
    except Exception:
        if new_release is not None and recorded:
            rollback(app, new_release, previous, recorded, "升級沒有完成")
        log_failure("升級沒有完成")
        raise SystemExit(1) from None
    finally:
        shutil.rmtree(stage, ignore_errors=True)
    keep = {new_release.name}
    if previous is not None:
        try:
            keep.add(previous.resolve().relative_to((app / "releases").resolve()).name)
        except ValueError:
            pass
    prune_releases(app / "releases", keep)
    try:
        from api.app.alerts import resolve_if_open

        resolve_if_open("upgrade.failed", "升級已完成")
    except Exception:
        pass
    print(f"upgrade.ok: {new_release}")


if __name__ == "__main__":
    try:
        run()
    except UpgradeError as exc:
        log_failure(exc.reason)
        raise SystemExit(1) from None
