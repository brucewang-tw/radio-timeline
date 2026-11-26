"""T-068：空資料庫 upgrade head → downgrade base → upgrade head。"""

import os
import subprocess
import sys
import uuid
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parents[2]
APP_TABLES = {
    "alembic_version",
    "alert_events",
    "audit_log",
    "channels",
    "import_jobs",
    "recordings",
    "settings",
    "transcription_segments",
    "transcriptions",
}


def _alembic(url: str, *args: str) -> None:
    env = os.environ.copy()
    env["DATABASE_URL"] = url
    proc = subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=90,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr


def _tables(url: str) -> set[str]:
    engine = create_engine(url)
    try:
        with engine.connect() as conn:
            rows = conn.execute(text(
                "SELECT tablename FROM pg_tables WHERE schemaname = 'public'"
            )).scalars()
            return set(rows)
    finally:
        engine.dispose()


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


def test_T068_empty_db_upgrade_downgrade_base_upgrade():
    raw = os.environ.get("TEST_DATABASE_URL")
    if not raw:
        pytest.skip("TEST_DATABASE_URL not set (needs real PostgreSQL)")
    src = make_url(raw)
    owner = src.username or "radio"
    name = "rt_t068_" + uuid.uuid4().hex[:12]
    url = src.set(database=name).render_as_string(hide_password=False)
    _createdb(name, owner)
    try:
        _alembic(url, "upgrade", "head")
        engine = create_engine(url)
        try:
            with engine.connect() as conn:
                revision = conn.execute(
                    text("SELECT version_num FROM alembic_version")
                ).scalar_one()
                is_test = conn.execute(text(
                    """
                    SELECT table_name FROM information_schema.columns
                    WHERE table_schema = 'public' AND column_name = 'is_test'
                    ORDER BY table_name
                    """
                )).scalars().all()
                retention = conn.execute(text(
                    "SELECT value FROM settings WHERE key = 'audio_retention_days'"
                )).scalar_one()
        finally:
            engine.dispose()
        assert revision == "0003"
        assert is_test == ["channels", "recordings"]
        assert retention == 14
        assert _tables(url) == APP_TABLES

        _alembic(url, "downgrade", "base")
        assert _tables(url) == {"alembic_version"}

        _alembic(url, "upgrade", "head")
        assert _tables(url) == APP_TABLES
        engine = create_engine(url)
        try:
            with engine.connect() as conn:
                revision = conn.execute(
                    text("SELECT version_num FROM alembic_version")
                ).scalar_one()
        finally:
            engine.dispose()
        assert revision == "0003"
    finally:
        _dropdb(name)
