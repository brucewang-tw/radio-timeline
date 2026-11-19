"""TK-47：用 tests/fixtures/export 跑完整匯入，並與舊版路徑放在同一個根目錄。

T-053–T-055 已在 api/tests/test_admin_import_source.py。
"""

import os
import shutil
import time
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import create_engine, delete, select
from sqlalchemy.orm import sessionmaker

from api.app.models import AuditLog, Channel, ImportJob, Recording, Setting, Transcription
from worker.config import WorkerSettings
from worker.importer.source import ROOTS_KEY, TIMEZONE_KEY
from worker.scheduler import import_tick
from worker.tests.audio import make_mp3

FIXTURE = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "export"
KEYS = ("118100", "121600", "121700", "4856125", "legacy")
UTC_0130 = datetime(2026, 11, 11, 1, 30, 15, tzinfo=UTC)
TAIPEI_0130 = datetime(2026, 11, 10, 17, 30, 15, tzinfo=UTC)


def _age(path):
    stamp = time.time() - 600
    os.utime(path, (stamp, stamp))
    return path


def _prepare(tmp: Path) -> Path:
    root = tmp / "export"
    shutil.copytree(FIXTURE, root)
    silence = next(root.rglob("*.mp3"))
    mismatch = root / "118100/2026/11/10/TSA_Tower_20261111_090000.mp3"
    legacy = root / "2026/11/11/legacy_20261111_013015.mp3"
    mismatch.parent.mkdir(parents=True, exist_ok=True)
    legacy.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(silence, mismatch)
    shutil.copy(silence, legacy)
    # 複製品要有不同內容，否則同一輪會被當成重複檔。
    make_mp3(mismatch, freq=910, seconds=1)
    make_mp3(legacy, freq=970, seconds=1)
    for path in root.rglob("*.mp3"):
        _age(path)
    return root


def _ours(session):
    return session.scalars(
        select(Recording).join(Channel).where(Channel.channel_key.in_(KEYS))
    ).all()


def _one(rows, suffix):
    found = [row for row in rows if row.source_path.endswith(suffix)]
    assert len(found) == 1, suffix
    return found[0]


def _channel(session, key):
    return session.scalar(select(Channel).where(Channel.channel_key == key))


def _clean(factory, root):
    with factory() as session:
        channel_ids = select(Channel.id).where(Channel.channel_key.in_(KEYS))
        recording_ids = select(Recording.id).where(Recording.channel_id.in_(channel_ids))
        session.execute(delete(Transcription).where(Transcription.recording_id.in_(recording_ids)))
        session.execute(delete(Recording).where(Recording.channel_id.in_(channel_ids)))
        session.execute(delete(ImportJob).where(ImportJob.scan_roots.contains([str(root)])))
        session.execute(delete(Channel).where(Channel.channel_key.in_(KEYS)))
        session.execute(delete(Setting).where(Setting.key.in_([ROOTS_KEY, TIMEZONE_KEY])))
        session.execute(delete(AuditLog).where(AuditLog.action == "channel.create"))
        session.commit()


def test_export_fixture_imports_with_legacy_and_rescan_is_stable(tmp_path):
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL not set (needs real PostgreSQL)")
    root = _prepare(tmp_path)
    store = tmp_path / "store"
    empty = tmp_path / "empty-env-root"
    store.mkdir()
    empty.mkdir()
    engine = create_engine(url)
    factory = sessionmaker(engine)
    _clean(factory, root)
    cfg = WorkerSettings(url, [str(empty)], str(store))
    try:
        with factory() as session:
            session.add(Setting(
                key=ROOTS_KEY, value=[str(root)],
                updated_at=datetime.now(UTC), updated_by="test",
            ))
            session.commit()
        first = import_tick(factory, cfg, trigger="manual")
        assert first.status == "succeeded"
        with factory() as session:
            job = session.get(ImportJob, first.job_id)
            assert job.scan_roots == [str(root)]
            assert job.files_seen == 8 and job.files_imported == 8 and job.files_failed == 0
            assert any(item["reason"] == "DIR_DATE_MISMATCH" for item in job.errors)
            rows = _ours(session)
            assert len(rows) == 8
            tower = _one(rows, "118100/2026/11/11/TSA_Tower_20261111_013015.mp3")
            north = _one(rows, "TSA_Tower_North_20261111_020000.mp3")
            ground_a = _one(rows, "121600/2026/11/11/TPE_Ground_20261111_013015.mp3")
            ground_b = _one(rows, "121700/2026/11/11/TPE_Ground_20261111_013015.mp3")
            qing = _one(rows, "青雲_20261111_013015.mp3")
            mismatch = _one(rows, "118100/2026/11/10/TSA_Tower_20261111_090000.mp3")
            legacy = _one(rows, "legacy_20261111_013015.mp3")
            # T-046
            ch_118 = _channel(session, "118100")
            assert tower.source_type == "airband" and tower.started_at == UTC_0130
            assert ch_118.name == "TSA_Tower" and ch_118.frequency_mhz == Decimal("118.1")
            assert ch_118.is_active is True
            assert north.started_at == datetime(2026, 11, 11, 2, 0, tzinfo=UTC)
            # T-047
            ch_485 = _channel(session, "4856125")
            assert qing.source_type == "airband" and qing.started_at == UTC_0130
            assert ch_485.name == "青雲" and ch_485.frequency_mhz == Decimal("485.6125")
            # T-048：同一個 template，兩個頻道
            assert _channel(session, "121600").name == "TPE_Ground"
            assert _channel(session, "121700").name == "TPE_Ground"
            assert _channel(session, "121600").frequency_mhz == Decimal("121.6")
            assert _channel(session, "121700").frequency_mhz == Decimal("121.7")
            assert ground_a.channel_id != ground_b.channel_id
            # T-049：自動建立、system audit；先看到的 template 留著
            for key in ("118100", "121600", "121700", "4856125", "legacy"):
                channel = _channel(session, key)
                audits = session.scalars(select(AuditLog).where(
                    AuditLog.action == "channel.create",
                    AuditLog.target_id == str(channel.id),
                )).all()
                assert len(audits) == 1 and audits[0].actor == "system"
            # T-051 的舊版路徑：時區仍是 UTC 時也用台北時間
            assert legacy.source_type == "ymd_channel_time"
            assert legacy.started_at == TAIPEI_0130
            assert _channel(session, "legacy").frequency_mhz is None
            # T-052
            assert mismatch.started_at == datetime(2026, 11, 11, 9, 0, tzinfo=UTC)
            started = {row.id: row.started_at for row in rows}

        # T-056／T-057：重掃不改 started_at、不重複匯入
        second = import_tick(factory, cfg, trigger="manual")
        assert second.status == "succeeded"
        with factory() as session:
            job = session.get(ImportJob, second.job_id)
            assert job.files_imported == 0 and job.files_skipped == 8
            again = _ours(session)
            assert len(again) == 8
            assert {row.id: row.started_at for row in again} == started
            assert _channel(session, "118100").name == "TSA_Tower"

        # T-050：停用後再掃，不匯入、不重新啟用、不改名
        with factory() as session:
            channel = _channel(session, "121700")
            channel.is_active = False
            session.commit()
        extra = root / "121700/2026/11/11/TPE_Ground_20261111_050000.mp3"
        _age(make_mp3(extra, freq=1010, seconds=1))
        third = import_tick(factory, cfg, trigger="manual")
        assert third.status == "partial"
        with factory() as session:
            job = session.get(ImportJob, third.job_id)
            assert any(item["reason"] == "CHANNEL_INACTIVE" for item in job.errors)
            assert job.files_imported == 0
            channel = _channel(session, "121700")
            assert channel.is_active is False and channel.name == "TPE_Ground"
            assert channel.frequency_mhz == Decimal("121.7")
            assert sum(1 for row in _ours(session) if row.channel_id == channel.id) == 1

        # T-051：改台北時間後，只有新的 airband 用新時區
        with factory() as session:
            session.add(Setting(
                key=TIMEZONE_KEY, value="Asia/Taipei",
                updated_at=datetime.now(UTC), updated_by="test",
            ))
            session.commit()
        late = root / "118100/2026/11/11/Later_20261111_013015.mp3"
        _age(make_mp3(late, freq=1110, seconds=1))
        fourth = import_tick(factory, cfg, trigger="manual")
        assert fourth.status == "partial"
        with factory() as session:
            original = _one(_ours(session), "118100/2026/11/11/TSA_Tower_20261111_013015.mp3")
            newer = _one(_ours(session), "Later_20261111_013015.mp3")
            legacy = _one(_ours(session), "legacy_20261111_013015.mp3")
            assert original.started_at == UTC_0130
            assert newer.started_at == TAIPEI_0130 and newer.source_type == "airband"
            assert legacy.started_at == TAIPEI_0130
            assert _channel(session, "118100").name == "TSA_Tower"
            assert _channel(session, "118100").frequency_mhz == Decimal("118.1")
    finally:
        _clean(factory, root)
        engine.dispose()
