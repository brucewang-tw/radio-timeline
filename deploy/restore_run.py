"""從一份備份還原資料庫。預設不還原設定檔，也不覆蓋已有資料。

校驗失敗或資料庫已有資料（未加 --force）時，不會停服務。
還原前先把現況 pg_dump 到 BACKUP_ROOT/.restore-safety-*（不進每日輪替）。
失敗訊息是 restore.failed，不含密碼或連線字串。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy.engine import make_url

from deploy.backup_run import COUNT_TABLES, libpq_url, table_counts

ROOT = Path(__file__).resolve().parents[1]
SERVICES = ("radio-api", "radio-worker", "radio-web")
LIVE_TABLES = (
    "channels",
    "recordings",
    "transcriptions",
    "transcription_segments",
    "import_jobs",
    "audit_log",
)


class RestoreState:
    stopped = False
    dropped = False
    safety: Path | None = None
    database_url = ""
    libpq = ""
    db_name = ""
    owner = "radio"


STATE = RestoreState()


def report_failure(reason: str) -> None:
    """還原失敗。reason 不得含密碼、token 或連線字串。"""
    message = f"restore.failed: {reason}"
    print(message, file=sys.stderr)
    subprocess.run(
        ["logger", "-t", "radio-restore", message],
        check=False,
        capture_output=True,
    )


def systemctl(*args: str) -> None:
    binary = os.environ.get("RADIO_SYSTEMCTL", "systemctl").split()
    subprocess.run([*binary, *args], check=False, capture_output=True)


def start_services() -> None:
    for name in SERVICES:
        systemctl("start", name)


def stop_services() -> None:
    for name in SERVICES:
        systemctl("stop", name)
    STATE.stopped = True


def recover() -> None:
    if STATE.dropped and STATE.safety and STATE.safety.is_file() and STATE.libpq:
        subprocess.run(
            ["pg_restore", "--no-owner", "--no-privileges", "-d", STATE.libpq, str(STATE.safety)],
            check=False,
            capture_output=True,
        )
        print(f"已嘗試用還原前副本放回資料庫：{STATE.safety}", file=sys.stderr)
    if STATE.stopped:
        start_services()
        print("已嘗試重新啟動 radio-api、radio-worker、radio-web。", file=sys.stderr)


def fail(reason: str, *, rollback: bool = True) -> None:
    if rollback:
        recover()
    report_failure(reason)
    raise SystemExit(1)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_backup(backup: Path) -> dict:
    manifest_path = backup / "manifest.json"
    if not manifest_path.is_file():
        fail("備份缺少 manifest.json。尚未停服務。")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        fail("manifest.json 無法讀取。尚未停服務。")
    files = manifest.get("files")
    if not isinstance(files, dict):
        fail("manifest 沒有檔案校驗。尚未停服務。")
    root = backup.resolve()
    for rel, info in files.items():
        if not isinstance(rel, str) or rel.startswith("/") or ".." in Path(rel).parts:
            fail("manifest 含不允許的路徑。尚未停服務。")
        path = (backup / rel).resolve()
        if path != root and root not in path.parents:
            fail("manifest 路徑超出備份目錄。尚未停服務。")
        if not path.is_file() or not isinstance(info, dict):
            fail(f"校驗失敗：{rel}。尚未停服務。")
        size = path.stat().st_size
        digest = sha256(path)
        if digest != info.get("sha256") or size != info.get("bytes"):
            fail(f"校驗失敗：{rel}。尚未停服務。")
    for required in ("db.dump", "transcripts.jsonl"):
        if required not in files:
            fail(f"備份缺少 {required}。尚未停服務。")
    return manifest


def has_live_data(url: str) -> bool:
    try:
        counts, _revision = table_counts(url)
    except Exception:
        fail("無法讀取目前資料庫。尚未停服務。")
    return any(int(counts.get(name, 0)) > 0 for name in LIVE_TABLES)


def safety_dump(url: str) -> Path:
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    root = Path(os.environ.get("BACKUP_ROOT", "/var/backups/radio-timeline"))
    dest_dir = root / f".restore-safety-{stamp}"
    try:
        dest_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    except OSError:
        dest_dir = Path(f"/tmp/.radio-restore-safety-{stamp}")
        dest_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    dest = dest_dir / "pre-restore.dump"
    proc = subprocess.run(
        ["pg_dump", "-Fc", "-f", str(dest), libpq_url(url)],
        check=False,
        capture_output=True,
    )
    if proc.returncode != 0 or not dest.is_file():
        fail("還原前無法保存目前資料庫。尚未停服務。")
    os.chmod(dest, 0o600)
    os.chmod(dest_dir, 0o700)
    STATE.safety = dest
    return dest


def replace_database(dump: Path) -> None:
    drop = subprocess.run(
        ["sudo", "-u", "postgres", "dropdb", "--if-exists", "--force", STATE.db_name],
        check=False,
        capture_output=True,
    )
    STATE.dropped = True
    if drop.returncode != 0:
        fail("無法刪除資料庫")
    created = subprocess.run(
        ["sudo", "-u", "postgres", "createdb", "-O", STATE.owner, STATE.db_name],
        check=False,
        capture_output=True,
    )
    if created.returncode != 0:
        fail("無法建立資料庫")
    restored = subprocess.run(
        ["pg_restore", "--no-owner", "--no-privileges", "-d", STATE.libpq, str(dump)],
        check=False,
        capture_output=True,
    )
    if restored.returncode != 0:
        fail("pg_restore 失敗")


def alembic_upgrade() -> None:
    env = os.environ.copy()
    env["DATABASE_URL"] = STATE.database_url
    proc = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=ROOT,
        env=env,
        check=False,
        capture_output=True,
    )
    if proc.returncode != 0:
        fail("alembic upgrade 失敗")


def reconcile() -> bool:
    env = os.environ.copy()
    env["DATABASE_URL"] = STATE.database_url
    prefix = os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else ""
    env["PYTHONPATH"] = str(ROOT) + prefix
    proc = subprocess.run(
        [sys.executable, "-m", "worker", "audio-reconcile", "--apply"],
        cwd=ROOT,
        env=env,
        check=False,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        fail("audio-reconcile 失敗")
    first = (proc.stdout or "").splitlines()[0] if proc.stdout else ""
    try:
        body = json.loads(first)
    except json.JSONDecodeError:
        return False
    return bool(body.get("applied"))


def health_ok() -> bool:
    custom = os.environ.get("RADIO_RESTORE_HEALTH_CMD", "").strip()
    if custom:
        return subprocess.run(custom, shell=True, check=False).returncode == 0
    for url in ("http://127.0.0.1/api/health", "http://127.0.0.1:8000/api/health"):
        proc = subprocess.run(["curl", "-sf", "-o", "/dev/null", url], check=False)
        if proc.returncode == 0:
            return True
    return False


def counts_match(manifest: dict, applied: bool) -> bool:
    counts, _revision = table_counts(STATE.database_url)
    expected = {name: int(manifest.get("counts", {}).get(name, 0)) for name in COUNT_TABLES}
    if applied:
        expected["audit_log"] = expected.get("audit_log", 0) + 1
    return counts == expected


def restore_config(backup: Path) -> None:
    env_src = backup / "config" / "env"
    if not env_src.is_file():
        fail("備份沒有 config/env。資料庫已還原，設定檔沒有覆蓋。")
    env_dest = Path(os.environ.get("RADIO_ENV_FILE", "/etc/radio-timeline/env"))
    os.chmod(env_dest, 0o600) if env_dest.exists() else None
    shutil.copyfile(env_src, env_dest)
    os.chmod(env_dest, 0o600)
    ht_src = backup / "config" / "htpasswd"
    if ht_src.is_file():
        ht_dest = Path(os.environ.get(
            "RADIO_HTPASSWD_FILE", "/etc/nginx/radio-timeline.htpasswd",
        ))
        shutil.copyfile(ht_src, ht_dest)
        os.chmod(ht_dest, 0o600)


def run(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="從備份目錄還原資料庫")
    parser.add_argument("--from", dest="source", required=True)
    parser.add_argument("--with-config", action="store_true")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args(argv)
    backup = Path(args.source)
    if not backup.is_dir():
        fail("找不到備份目錄。尚未停服務。")
    manifest = verify_backup(backup)
    database_url = os.environ.get("DATABASE_URL", "").strip()
    if not database_url:
        fail("缺少 DATABASE_URL。尚未停服務。")
    try:
        parsed = make_url(database_url)
    except Exception:
        fail("DATABASE_URL 無法解析。尚未停服務。")
    if not parsed.database:
        fail("DATABASE_URL 沒有資料庫名稱。尚未停服務。")
    STATE.database_url = database_url
    STATE.libpq = libpq_url(database_url)
    STATE.db_name = parsed.database
    STATE.owner = parsed.username or "radio"
    if has_live_data(database_url) and not args.force:
        fail("資料庫已有頻道、錄音或其他資料。若要覆蓋請加 --force。尚未停服務。")
    safety = safety_dump(database_url)
    stop_services()
    replace_database(backup / "db.dump")
    alembic_upgrade()
    applied = reconcile()
    start_services()
    STATE.stopped = False
    if not health_ok():
        fail("health 沒有回 200。資料庫已是還原後的內容，服務已啟動。", rollback=False)
    if not counts_match(manifest, applied):
        fail("資料表筆數與 manifest 不符。資料庫已是還原後的內容。", rollback=False)
    if args.with_config:
        restore_config(backup)
        print("已還原 config/env 與 htpasswd。")
    else:
        print("沒有還原設定檔。")
    print(f"restore.ok: 還原前副本在 {safety}")


if __name__ == "__main__":
    try:
        run()
    except SystemExit:
        raise
    except Exception:
        fail("還原沒有完成")
