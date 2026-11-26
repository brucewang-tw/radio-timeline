"""建立一份資料庫與設定備份。音訊不備份。

失敗時結束碼 1，並寫 backup.failed 到 stderr，同時送 backup.failed 告警。
告警送出失敗不得改掉原本的結束碼。
輪替只刪 BACKUP_ROOT 裡名稱為 YYYYMMDDTHHMMSSZ 的目錄。
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import create_engine, text

from api.app.timefmt import iso

ROOT = Path(__file__).resolve().parents[1]
STAMP_RE = re.compile(r"^[0-9]{8}T[0-9]{6}Z$")
PARTIAL_RE = re.compile(r"^\.partial-[0-9]{8}T[0-9]{6}Z$")
COUNT_TABLES = (
    "channels",
    "recordings",
    "transcriptions",
    "transcription_segments",
    "import_jobs",
    "settings",
    "audit_log",
)


def report_failure(reason: str) -> None:
    """TK-56：backup.failed。reason 不得含密碼、token 或連線字串。"""
    message = f"backup.failed: {reason}"
    print(message, file=sys.stderr)
    subprocess.run(
        ["logger", "-t", "radio-backup", message],
        check=False,
        capture_output=True,
    )
    try:
        from api.app.alerts import notify_failure

        notify_failure("backup.failed", "error", f"備份失敗：{reason}")
    except Exception:
        pass


def fail(reason: str) -> None:
    report_failure(reason)
    raise SystemExit(1)


def libpq_url(url: str) -> str:
    if "://" not in url:
        fail("DATABASE_URL 不是 PostgreSQL 連線")
    scheme, rest = url.split("://", 1)
    base = scheme.split("+", 1)[0]
    if base not in {"postgresql", "postgres"}:
        fail("DATABASE_URL 不是 PostgreSQL 連線")
    return f"postgresql://{rest}"


def parse_keep(raw: str) -> int:
    if not raw.isdigit():
        fail("BACKUP_KEEP 必須是 1 到 365 的整數")
    value = int(raw)
    if value < 1 or value > 365:
        fail("BACKUP_KEEP 必須是 1 到 365 的整數")
    return value


def inside(root: Path, path: Path) -> bool:
    root_r = root.resolve()
    path_r = path.resolve()
    return path_r != root_r and root_r in path_r.parents


def safe_rmtree(root: Path, path: Path) -> None:
    if path.is_symlink() or not path.is_dir():
        return
    if path.parent.resolve() != root.resolve() or not inside(root, path):
        fail("拒絕刪除 BACKUP_ROOT 以外的路徑")
    shutil.rmtree(path)


def cleanup_partials(root: Path) -> None:
    for child in root.iterdir():
        if child.is_symlink() or not child.is_dir():
            continue
        if PARTIAL_RE.fullmatch(child.name):
            safe_rmtree(root, child)


def complete_backups(root: Path) -> list[Path]:
    found: list[Path] = []
    for child in root.iterdir():
        if child.is_symlink() or not child.is_dir():
            continue
        if STAMP_RE.fullmatch(child.name):
            found.append(child)
    return sorted(found, key=lambda item: item.name)


def prune(root: Path, keep: int) -> None:
    items = complete_backups(root)
    if len(items) <= keep:
        return
    for item in items[:-keep]:
        safe_rmtree(root, item)


def lock_file(path: Path) -> None:
    os.chmod(path, 0o600)


def lock_dir(path: Path) -> None:
    os.chmod(path, 0o700)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def file_info(path: Path) -> dict[str, int | str]:
    return {"sha256": sha256(path), "bytes": path.stat().st_size}


def export_transcripts(url: str, path: Path) -> None:
    engine = create_engine(url)
    try:
        with engine.connect() as conn:
            rows = conn.execute(text(
                """
                SELECT c.channel_key, r.started_at, t.full_text,
                       COALESCE(
                         json_agg(
                           json_build_object(
                             'sequence', s.sequence,
                             'start_ms', s.start_ms,
                             'end_ms', s.end_ms,
                             'text', s.text
                           )
                           ORDER BY s.sequence
                         ) FILTER (WHERE s.id IS NOT NULL),
                         '[]'::json
                       ) AS segments
                FROM recordings r
                JOIN channels c ON c.id = r.channel_id
                LEFT JOIN transcriptions t ON t.recording_id = r.id
                LEFT JOIN transcription_segments s ON s.transcription_id = t.id
                GROUP BY r.id, c.channel_key, r.started_at, t.full_text
                ORDER BY r.started_at, c.channel_key
                """
            ))
            with path.open("w", encoding="utf-8") as handle:
                for channel_key, started_at, full_text, segments in rows:
                    if isinstance(segments, str):
                        segments = json.loads(segments)
                    line = {
                        "channel_key": channel_key,
                        "started_at": iso(started_at),
                        "full_text": full_text,
                        "segments": segments or [],
                    }
                    handle.write(json.dumps(line, ensure_ascii=False) + "\n")
    finally:
        engine.dispose()
    lock_file(path)


def table_counts(url: str) -> tuple[dict[str, int], str]:
    engine = create_engine(url)
    try:
        with engine.connect() as conn:
            counts: dict[str, int] = {}
            for name in COUNT_TABLES:
                counts[name] = int(conn.execute(text(f"SELECT count(*) FROM {name}")).scalar_one())
            revision = conn.execute(text(
                "SELECT version_num FROM alembic_version ORDER BY version_num"
            )).scalars().all()
    finally:
        engine.dispose()
    return counts, "".join(revision) if len(revision) == 1 else ",".join(revision)


def copy_config(dest: Path, env_file: Path, htpasswd: Path | None) -> None:
    dest.mkdir(mode=0o700)
    target = dest / "env"
    shutil.copyfile(env_file, target)
    lock_file(target)
    if htpasswd is not None and htpasswd.is_file():
        secret = dest / "htpasswd"
        shutil.copyfile(htpasswd, secret)
        lock_file(secret)
    lock_dir(dest)


def write_manifest(dest: Path, counts: dict[str, int], revision: str, created_at: str) -> None:
    version = (ROOT / "VERSION").read_text(encoding="utf-8").strip() or "unknown"
    files: dict[str, dict[str, int | str]] = {}
    for path in sorted(item for item in dest.rglob("*") if item.is_file()):
        rel = path.relative_to(dest).as_posix()
        files[rel] = file_info(path)
    body = {
        "version": version,
        "alembic_revision": revision,
        "created_at": created_at,
        "counts": counts,
        "files": files,
    }
    manifest = dest / "manifest.json"
    manifest.write_text(json.dumps(body, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    lock_file(manifest)


def pg_dump(url: str, dest: Path) -> None:
    proc = subprocess.run(
        ["pg_dump", "-Fc", "-f", str(dest), libpq_url(url)],
        check=False,
        capture_output=True,
    )
    if proc.returncode != 0 or not dest.is_file() or dest.stat().st_size == 0:
        fail("pg_dump 失敗")
    lock_file(dest)


def run() -> None:
    database_url = os.environ.get("DATABASE_URL", "").strip()
    if not database_url:
        fail("缺少 DATABASE_URL")
    backup_root = Path(os.environ.get("BACKUP_ROOT", "/var/backups/radio-timeline"))
    if not backup_root.is_absolute():
        fail("BACKUP_ROOT 必須是絕對路徑")
    keep = parse_keep(os.environ.get("BACKUP_KEEP", "14"))
    env_file = Path(os.environ.get("RADIO_ENV_FILE", "/etc/radio-timeline/env"))
    if not env_file.is_file():
        fail("找不到要備份的環境檔")
    htpasswd_raw = os.environ.get("RADIO_HTPASSWD_FILE", "/etc/nginx/radio-timeline.htpasswd")
    htpasswd = Path(htpasswd_raw) if htpasswd_raw else None

    try:
        backup_root.mkdir(mode=0o700, parents=True, exist_ok=True)
    except OSError:
        fail("BACKUP_ROOT 無法建立")
    if not backup_root.is_dir() or backup_root.is_symlink():
        fail("BACKUP_ROOT 不是目錄")
    if not os.access(backup_root, os.W_OK | os.X_OK):
        fail("BACKUP_ROOT 不可寫")

    cleanup_partials(backup_root)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    partial = backup_root / f".partial-{stamp}"
    final = backup_root / stamp
    if final.exists() or partial.exists():
        fail("同一個時間戳的備份已存在")
    partial.mkdir(mode=0o700)
    lock_dir(partial)
    try:
        pg_dump(database_url, partial / "db.dump")
        export_transcripts(database_url, partial / "transcripts.jsonl")
        copy_config(partial / "config", env_file, htpasswd)
        counts, revision = table_counts(database_url)
        write_manifest(partial, counts, revision, iso(datetime.now(UTC)) or "")
        os.rename(partial, final)
        lock_dir(final)
    except SystemExit:
        if partial.exists():
            safe_rmtree(backup_root, partial)
        raise
    except Exception:
        if partial.exists():
            safe_rmtree(backup_root, partial)
        fail("備份沒有完成")
    prune(backup_root, keep)
    try:
        from api.app.alerts import resolve_if_open

        resolve_if_open("backup.failed", "備份已完成")
    except Exception:
        pass
    print(f"backup.ok: {final.name}")


if __name__ == "__main__":
    try:
        run()
    except SystemExit:
        raise
    except Exception:
        fail("備份沒有完成")
