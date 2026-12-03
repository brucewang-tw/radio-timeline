"""T-086：回歸樣本的解析、頻道、started_at、時長與去重。只用暫存資料庫與暫存 STORAGE_ROOT。"""

import json
import os
import re
import shutil
import subprocess
import sys
import time
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

from api.app.models import Channel, ImportJob, Recording, Setting
from worker.config import WorkerSettings
from worker.importer.ingest import probe_duration_ms
from worker.importer.parser import ParsedFile, parse_under_root
from worker.importer.source import TIMEZONE_KEY
from worker.scheduler import import_tick

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "tests" / "fixtures" / "regression"
NAME_RE = re.compile(r"^([A-Za-z0-9]{1,32})_(\d{8})_(\d{6})\.mp3$")
STARTED_RE = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z")
MAX_CLIPS = 20
MAX_BYTES = 20 * 1024 * 1024


def _manifest() -> dict:
    return json.loads((FIXTURE / "manifest.json").read_text(encoding="utf-8"))


def _started(raw: str) -> datetime:
    return datetime.fromisoformat(raw.replace("Z", "+00:00"))


def _age(path: Path) -> None:
    stamp = time.time() - 600
    os.utime(path, (stamp, stamp))


def test_T086_manifest_matches_airband_files():
    data = _manifest()
    items = data["items"]
    files = sorted(p for p in FIXTURE.rglob("*.mp3"))
    assert 1 <= len(items) <= MAX_CLIPS
    assert len(files) == len(items)
    assert sum(path.stat().st_size for path in files) <= MAX_BYTES
    assert data["import_timezone"] in {"UTC", "Asia/Taipei"}
    listed = {item["file"] for item in items}
    assert listed == {path.relative_to(FIXTURE).as_posix() for path in files}
    for item in items:
        rel = Path(item["file"])
        assert NAME_RE.fullmatch(rel.name)
        assert rel.name.startswith(item["channel_key"] + "_")
        assert len(rel.parts) == 5
        assert rel.parts[0] == item["channel_key"]
        assert STARTED_RE.fullmatch(item["started_at"])
        parsed = parse_under_root(FIXTURE / rel, FIXTURE, import_timezone=data["import_timezone"])
        assert isinstance(parsed, ParsedFile)
        assert parsed.source_type == "airband"
        assert parsed.channel_key == item["channel_key"]
        assert parsed.frequency_mhz == Decimal(item["frequency_mhz"])
        assert parsed.started_at == _started(item["started_at"])
        duration = probe_duration_ms(str(FIXTURE / rel))
        assert abs(duration - item["duration_ms"]) <= item["duration_tolerance_ms"]


def _createdb(name: str, owner: str) -> None:
    proc = subprocess.run(
        ["sudo", "-u", "postgres", "createdb", "-O", owner, name],
        capture_output=True, text=True, timeout=30,
    )
    if proc.returncode != 0:
        pytest.skip(f"無法建立暫存資料庫：{proc.stderr.strip()}")


def _dropdb(name: str) -> None:
    subprocess.run(
        ["sudo", "-u", "postgres", "dropdb", "--if-exists", "--force", name],
        capture_output=True, text=True, timeout=30, check=False,
    )


def _ephemeral_url() -> tuple[str, str]:
    raw = os.environ.get("TEST_DATABASE_URL")
    if not raw:
        pytest.skip("TEST_DATABASE_URL not set (needs real PostgreSQL)")
    src = make_url(raw)
    owner = src.username or "radio"
    name = "rt_t086_" + uuid.uuid4().hex[:12]
    assert name != "radio_timeline"
    assert name != src.database
    _createdb(name, owner)
    return src.set(database=name).render_as_string(hide_password=False), name


def _migrate(url: str) -> None:
    env = os.environ.copy()
    env["DATABASE_URL"] = url
    proc = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=90,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_T086_import_matches_manifest_and_dedups(tmp_path):
    data = _manifest()
    url, name = _ephemeral_url()
    try:
        _migrate(url)
        root = tmp_path / "regression"
        store = tmp_path / "storage"
        shutil.copytree(FIXTURE, root)
        for path in root.rglob("*.mp3"):
            _age(path)
        engine = create_engine(url)
        factory = sessionmaker(engine)
        cfg = WorkerSettings(url, [str(root)], str(store))
        with factory() as session:
            session.add(Setting(
                key=TIMEZONE_KEY, value=data["import_timezone"],
                updated_at=datetime.now(UTC), updated_by="test",
            ))
            session.commit()
        # 正式庫的連線字串不參與這次匯入。
        saved_url = os.environ.get("DATABASE_URL")
        os.environ["DATABASE_URL"] = "postgresql+psycopg://invalid:invalid@127.0.0.1:1/radio_timeline"
        try:
            first = import_tick(factory, cfg, trigger="manual")
            assert first.status == "succeeded"
            with factory() as session:
                current = session.execute(text("select current_database()")).scalar_one()
                assert current == name
                assert current != "radio_timeline"
                rows = session.scalars(select(Recording)).all()
                assert len(rows) == len(data["items"])
                ids = {}
                for item in data["items"]:
                    found = [row for row in rows if row.source_path.endswith(item["file"])]
                    assert len(found) == 1, item["file"]
                    rec = found[0]
                    ids[item["file"]] = rec.id
                    channel = session.get(Channel, rec.channel_id)
                    assert channel.channel_key == item["channel_key"]
                    assert channel.frequency_mhz == Decimal(item["frequency_mhz"])
                    assert channel.is_active is True
                    assert rec.source_type == "airband"
                    delta = abs(rec.started_at - _started(item["started_at"]))
                    assert delta <= timedelta(milliseconds=item["started_at_tolerance_ms"])
                    assert abs(rec.duration_ms - item["duration_ms"]) <= item[
                        "duration_tolerance_ms"]
                    dest = (store / rec.storage_key).resolve()
                    assert dest.is_file()
                    assert store.resolve() in dest.parents
                started = {row.id: row.started_at for row in rows}

            second = import_tick(factory, cfg, trigger="manual")
            assert second.status == "succeeded"
            with factory() as session:
                job = session.get(ImportJob, second.job_id)
                assert job.files_imported == 0
                assert job.files_skipped == len(data["items"])
                again = session.scalars(select(Recording)).all()
                assert len(again) == len(data["items"])
                assert {row.id: row.started_at for row in again} == started

            original = next(root.rglob("118100_20261111_013015.mp3"))
            duplicate = original.with_name("118100_20261111_051500.mp3")
            shutil.copy(original, duplicate)
            _age(duplicate)
            third = import_tick(factory, cfg, trigger="manual")
            assert third.status == "succeeded"
            with factory() as session:
                again = session.scalars(select(Recording)).all()
                assert len(again) == len(data["items"])
                moved = session.get(Recording, ids[original.relative_to(root).as_posix()])
                assert moved.source_path.endswith("118100_20261111_051500.mp3")
                assert moved.started_at == started[moved.id]
                assert not any(
                    "radio-timeline/audio" in row.storage_key or row.storage_key.startswith("/")
                    for row in again
                )
        finally:
            if saved_url is None:
                os.environ.pop("DATABASE_URL", None)
            else:
                os.environ["DATABASE_URL"] = saved_url
            engine.dispose()
    finally:
        _dropdb(name)
