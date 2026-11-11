import os
import time
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from api.app.models import Channel, Recording, Transcription
from worker.importer.dedupe import decide_all
from worker.importer.ingest import INVALID_AUDIO, import_one, probe_duration_ms
from worker.importer.scanner import db_channel_lookup, db_known_source, scan
from worker.tests.audio import make_mp3

NOW = time.time()


def age(p):
    os.utime(p, (NOW - 600, NOW - 600))
    return p


@pytest.fixture
def ch(db_session):
    c = Channel(channel_key="ing", name="ingest", is_active=True)
    db_session.add(c)
    db_session.flush()
    return c


def run(s, src, store):
    sr = scan([src], known_source=db_known_source(s), channel_lookup=db_channel_lookup(s),
              now=NOW)
    d = decide_all(s, sr.candidates)
    return [import_one(s, x, store) for x in d.of("new")]


def test_T013_single_import(db_session, ch, tmp_path):
    src, store = tmp_path / "audio", tmp_path / "store"
    # 台北 2026-11-05 00:30:15 = UTC 11-04 16:30:15 → 儲存日期以台北計
    p = age(make_mp3(src / "2026/11/05/ing_20261105_003015.mp3"))
    before = p.read_bytes()
    [r] = run(db_session, src, store)
    assert r.kind == "imported", r
    rec = db_session.get(Recording, r.recording_id)
    assert rec.storage_key == f"{ch.id}/2026/11/05/{rec.id}.mp3"
    dest = store / rec.storage_key
    assert dest.is_file() and dest.read_bytes() == before
    assert p.is_file() and p.read_bytes() == before  # 原始檔仍在、未修改
    assert rec.status == "imported" and rec.started_at == datetime(2026, 11, 4, 16, 30, 15,
                                                                   tzinfo=UTC)
    assert 1900 < rec.duration_ms < 2200
    assert rec.ended_at - rec.started_at == timedelta(milliseconds=rec.duration_ms)
    assert db_session.query(Recording).count() == 1
    ts = db_session.query(Transcription).all()
    assert len(ts) == 1 and ts[0].recording_id == rec.id and ts[0].status == "pending"
    assert run(db_session, src, store) == []  # 重掃不重複匯入


@pytest.mark.parametrize("data", [b"", os.urandom(4000), b"ID3" + b"\0" * 200])
def test_T018_corrupt_mp3(db_session, ch, tmp_path, data):
    src, store = tmp_path / "audio", tmp_path / "store"
    p = src / "2026/11/04/ing_20261104_093015.mp3"
    p.parent.mkdir(parents=True)
    p.write_bytes(data)
    age(p)
    [r] = run(db_session, src, store)
    assert r.kind == "error" and r.reason == INVALID_AUDIO
    assert db_session.query(Recording).count() == 0
    assert db_session.query(Transcription).count() == 0
    assert not store.exists() or not any(f.is_file() for f in store.rglob("*"))
    assert p.read_bytes() == data


def test_airband_import_writes_source_type(db_session, tmp_path):
    ch = Channel(channel_key="118100", name="塔台", frequency_mhz=Decimal("118.1"), is_active=True)
    db_session.add(ch)
    db_session.flush()
    src, store = tmp_path / "audio", tmp_path / "store"
    age(make_mp3(src / "118100/2026/11/11/TSA_Tower_20261111_013015.mp3"))
    [r] = run(db_session, src, store)
    assert r.kind == "imported", r
    rec = db_session.get(Recording, r.recording_id)
    assert rec.source_type == "airband"
    assert rec.channel_id == ch.id
    assert rec.started_at == datetime(2026, 11, 11, 1, 30, 15, tzinfo=UTC)


def test_probe_zero_duration(tmp_path, monkeypatch):
    import worker.importer.ingest as ing
    fake = tmp_path / "fakeprobe"
    fake.write_text('#!/bin/sh\necho \'{"streams":[{"codec_type":"audio"}],'
                    '"format":{"duration":"0.000"}}\'\n')
    fake.chmod(0o755)
    monkeypatch.setattr(ing, "FFPROBE", str(fake))
    with pytest.raises(ing.InvalidAudio, match="0"):
        probe_duration_ms(str(tmp_path / "x.mp3"))


def test_io_error_on_storage(db_session, ch, tmp_path):
    src = tmp_path / "audio"
    age(make_mp3(src / "2026/11/04/ing_20261104_093015.mp3"))
    store = tmp_path / "store_is_file"
    store.write_text("x")  # 無法建目錄 → IO_ERROR
    [r] = run(db_session, src, store)
    assert r.kind == "error" and r.reason == "IO_ERROR"
    assert db_session.query(Recording).count() == 0
