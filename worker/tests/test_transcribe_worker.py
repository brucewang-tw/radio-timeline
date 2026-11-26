"""TK-13 整合測試：真 PostgreSQL＋mock 引擎；匯入 → worker → completed（自動公開）。"""
import os
import time

import pytest
from sqlalchemy import create_engine, delete, select
from sqlalchemy.orm import sessionmaker

from api.app.models import Channel, ImportJob, Recording, Transcription, TranscriptionSegment
from worker.importer.job import run_import_job
from worker.tests.audio import make_mp3
from worker.transcribe.engine import (
    RawSegment,
    RawTranscript,
    TranscriptionEngine,
    TranscriptionError,
)
from worker.transcribe.worker import TranscriptionWorker, public_transcriptions

NOW = time.time()


class FakeEngine(TranscriptionEngine):
    name = "fake"

    def __init__(self, segments=None, exc=None):
        self.segments, self.exc, self.calls = segments or [], exc, []

    def transcribe(self, path):
        self.calls.append(path)
        if self.exc:
            raise self.exc
        return RawTranscript("fake:test", "zh", 2.0, self.segments)


SPEECH = [RawSegment(0.0, 0.8, "塔台你好。"), RawSegment(1.0, 1.9, "这里是紧急频道。")]


@pytest.fixture
def factory():
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL not set (needs real PostgreSQL)")
    eng = create_engine(url)
    f = sessionmaker(eng)

    def clean():
        with f() as s:
            s.execute(delete(TranscriptionSegment))
            s.execute(delete(Transcription))
            s.execute(delete(Recording))
            s.execute(delete(ImportJob))
            s.execute(delete(Channel).where(Channel.channel_key == "tw"))
            s.commit()
    clean()
    with f() as s:
        s.add(Channel(channel_key="tw", name="tw", is_active=True))
        s.commit()
    yield f
    clean()
    eng.dispose()


def imported(f, tmp_path, n=1):
    src, store = tmp_path / "audio", tmp_path / "store"
    for i in range(n):
        p = make_mp3(src / f"2026/11/04/tw_20261104_09301{i}.mp3", freq=500 + 100 * i)
        os.utime(p, (NOW - 600, NOW - 600))
    o = run_import_job(f, [str(src)], str(store), trigger="manual", now=NOW)
    assert o.status == "succeeded"
    return store


def tr(f):
    with f() as s:
        return s.execute(select(Transcription)).scalars().all()


def test_pending_to_completed_with_segments(factory, tmp_path):
    store = imported(factory, tmp_path)
    (t0,) = tr(factory)
    assert t0.status == "pending"
    eng = FakeEngine(SPEECH)
    w = TranscriptionWorker(factory, eng, str(store))
    out = w.tick()
    assert [o.status for o in out] == ["completed"] and len(eng.calls) == 1
    with factory() as s:
        t = s.get(Transcription, t0.id)
        r = s.get(Recording, t.recording_id)
        segs = s.scalars(select(TranscriptionSegment).where(
            TranscriptionSegment.transcription_id == t.id)
            .order_by(TranscriptionSegment.sequence)).all()
        assert (t.status, t.engine, t.language) == ("completed", "fake:test", "zh")
        assert t.completed_at is not None and r.status == "ready"
        assert t.processing_ms is not None and t.processing_ms >= 0
        assert [x.text for x in segs] == ["塔臺你好。", "這裡是緊急頻道。"]
        assert t.full_text == "塔臺你好。\n這裡是緊急頻道。"
        assert all(0 <= x.start_ms < x.end_ms <= r.duration_ms for x in segs)
        # 自動公開（F-007）：completed 即出現在公開查詢
        assert [x.id for x in s.scalars(public_transcriptions())] == [t.id]
    assert w.tick() == []  # 沒有 pending，不重複處理


def test_T008_not_completed_is_not_public(factory, tmp_path):
    store = imported(factory, tmp_path)
    w = TranscriptionWorker(factory, FakeEngine(SPEECH), str(store))
    with factory() as s:
        assert s.scalars(public_transcriptions()).all() == []  # pending
    (tid,) = w.claim(1)
    with factory() as s:
        assert s.get(Transcription, tid).status == "processing"
        assert s.scalars(public_transcriptions()).all() == []  # processing
        assert s.scalars(select(TranscriptionSegment)).all() == []


def test_empty_result_completed(factory, tmp_path):
    store = imported(factory, tmp_path)
    w = TranscriptionWorker(factory, FakeEngine([RawSegment(0, 1, "  ")]), str(store))
    assert [o.status for o in w.tick()] == ["completed"]
    (t,) = tr(factory)
    assert (t.status, t.full_text) == ("completed", "")
    with factory() as s:
        assert s.scalars(select(TranscriptionSegment)).all() == []
        assert s.get(Recording, t.recording_id).status == "ready"


def test_unreadable_audio_marks_recording_error(factory, tmp_path):
    store = imported(factory, tmp_path)
    with factory() as s:
        r = s.execute(select(Recording)).scalar_one()
    (store / r.storage_key).unlink()
    eng = FakeEngine(SPEECH)
    out = TranscriptionWorker(factory, eng, str(store)).tick()
    assert out[0].status == "failed" and eng.calls == []
    (t,) = tr(factory)
    assert t.status == "failed" and t.last_error.startswith("AUDIO_UNREADABLE")
    with factory() as s:
        assert s.get(Recording, r.id).status == "error"
        assert s.scalars(public_transcriptions()).all() == []


def test_corrupt_audio_marks_recording_error(factory, tmp_path):
    store = imported(factory, tmp_path)
    with factory() as s:
        r = s.execute(select(Recording)).scalar_one()
    (store / r.storage_key).write_bytes(b"not audio")
    TranscriptionWorker(factory, FakeEngine(SPEECH), str(store)).tick()
    with factory() as s:
        assert s.get(Recording, r.id).status == "error"


def test_engine_error_not_completed(factory, tmp_path):
    store = imported(factory, tmp_path)
    w = TranscriptionWorker(factory, FakeEngine(exc=TranscriptionError("boom")), str(store))
    out = w.tick()
    assert out[0].status != "completed"
    (t,) = tr(factory)
    assert t.status != "completed" and "boom" in t.last_error
    with factory() as s:
        assert s.get(Recording, t.recording_id).status == "imported"


def test_concurrency_setting(factory, tmp_path):
    store = imported(factory, tmp_path, n=3)
    w1 = TranscriptionWorker(factory, FakeEngine(SPEECH), str(store), concurrency=1)
    assert len(w1.tick()) == 1
    w2 = TranscriptionWorker(factory, FakeEngine(SPEECH), str(store), concurrency=2)
    assert len(w2.tick()) == 2
    assert sorted(t.status for t in tr(factory)) == ["completed"] * 3


def test_recover_stale_processing(factory, tmp_path):
    store = imported(factory, tmp_path)
    w = TranscriptionWorker(factory, FakeEngine(SPEECH), str(store))
    w.claim(1)
    assert w.recover_stale() == 1
    assert tr(factory)[0].status == "pending"
