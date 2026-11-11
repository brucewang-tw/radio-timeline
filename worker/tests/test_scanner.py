import os
import time
import uuid
from datetime import UTC, datetime
from decimal import Decimal

import pytest

from worker.importer.parser import BAD_FILENAME, BAD_FREQ_DIR, DIR_DATE_MISMATCH, INVALID_TIMESTAMP
from worker.importer.scanner import (
    CHANNEL_INACTIVE,
    UNKNOWN_CHANNEL,
    ChannelInfo,
    scan,
)

NOW = time.time()
CH = {"twr": ChannelInfo(uuid.uuid4(), "twr", True), "off": ChannelInfo(uuid.uuid4(), "off", False)}


def lookup(key):
    return CH.get(key)


def never_known(*_):
    return False


def mk(root, rel, age=600, data=b"ID3data"):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    os.utime(p, (NOW - age, NOW - age))
    return p


def snapshot(root):
    return sorted((str(p), p.stat().st_size, p.stat().st_mtime) for p in root.rglob("*"))


def run(root, **kw):
    kw.setdefault("known_source", never_known)
    return scan([root], channel_lookup=lookup, now=NOW, **kw)


def test_happy_path_candidate(tmp_path):
    mk(tmp_path, "2026/11/04/twr_20261104_093015.mp3")
    r = run(tmp_path)
    assert [c.channel_key for c in r.candidates] == ["twr"]
    assert r.candidates[0].channel_id == CH["twr"].id
    assert r.errors == []


def test_T037_part_tmp_other_ext_ignored_without_error(tmp_path):
    mk(tmp_path, "2026/11/04/twr_20261104_093015.mp3.part")
    mk(tmp_path, "2026/11/04/twr_20261104_093016.tmp")
    mk(tmp_path, "2026/11/04/notes.txt")
    r = run(tmp_path)
    assert r.files_seen == 0 and r.candidates == [] and r.errors == []
    # 改名為 .mp3 後下輪匯入
    os.rename(tmp_path / "2026/11/04/twr_20261104_093015.mp3.part",
              tmp_path / "2026/11/04/twr_20261104_093015.mp3")
    assert len(run(tmp_path).candidates) == 1


def test_T016_recent_mtime_skipped_this_round(tmp_path):
    mk(tmp_path, "2026/11/04/twr_20261104_093015.mp3", age=10)
    r = run(tmp_path)
    assert r.candidates == [] and r.errors == [] and len(r.skipped_too_new) == 1
    r2 = scan([tmp_path], known_source=never_known, channel_lookup=lookup, now=NOW + 120)
    assert len(r2.candidates) == 1


def test_known_source_fast_skip(tmp_path):
    p = mk(tmp_path, "2026/11/04/twr_20261104_093015.mp3")
    r = run(tmp_path, known_source=lambda path, size, mt: path == str(p))
    assert r.candidates == [] and r.skipped_known == [str(p)]


def test_T017_unknown_channel(tmp_path):
    mk(tmp_path, "2026/11/04/zzz_20261104_093015.mp3")
    r = run(tmp_path)
    assert r.candidates == [] and [e.reason for e in r.errors] == [UNKNOWN_CHANNEL]


def test_T041_then_channel_added_next_round(tmp_path):
    mk(tmp_path, "2026/11/04/new1_20261104_093015.mp3")
    assert run(tmp_path).errors[0].reason == UNKNOWN_CHANNEL
    CH["new1"] = ChannelInfo(uuid.uuid4(), "new1", True)
    try:
        assert len(run(tmp_path).candidates) == 1
    finally:
        del CH["new1"]


def test_channel_inactive(tmp_path):
    mk(tmp_path, "2026/11/04/off_20261104_093015.mp3")
    r = run(tmp_path)
    assert r.candidates == [] and [e.reason for e in r.errors] == [CHANNEL_INACTIVE]


@pytest.mark.parametrize("name,reason", [("abc.mp3", BAD_FILENAME),
                                         ("twr_20261332_256000.mp3", INVALID_TIMESTAMP)])
def test_parse_errors_propagate(tmp_path, name, reason):
    mk(tmp_path, f"2026/11/04/{name}")
    r = run(tmp_path)
    assert r.candidates == [] and [e.reason for e in r.errors] == [reason]


def test_R01_dir_mismatch_still_candidate_with_warning(tmp_path):
    mk(tmp_path, "2026/11/03/twr_20261104_093015.mp3")
    r = run(tmp_path)
    assert len(r.candidates) == 1 and [e.reason for e in r.errors] == [DIR_DATE_MISMATCH]


def test_uppercase_ext_and_key(tmp_path):
    mk(tmp_path, "2026/11/04/TWR_20261104_093015.MP3")
    assert run(tmp_path).candidates[0].channel_key == "twr"


def test_airband_fixture_dispatches_by_relative_path():
    root = os.path.abspath(
        os.path.join(os.path.dirname(__file__), "..", "..", "tests", "fixtures", "export"),
    )
    keys = {
        "118100": ChannelInfo(uuid.uuid4(), "118100", True),
        "121600": ChannelInfo(uuid.uuid4(), "121600", True),
        "121700": ChannelInfo(uuid.uuid4(), "121700", True),
        "4856125": ChannelInfo(uuid.uuid4(), "4856125", True),
    }
    r = scan([root], known_source=never_known, channel_lookup=keys.get, now=NOW + 10**9)
    got = {(c.channel_key, c.template, c.frequency_mhz, c.started_at) for c in r.candidates}
    assert r.errors == []
    assert ("118100", "TSA_Tower", Decimal("118.1"),
            datetime(2026, 11, 11, 1, 30, 15, tzinfo=UTC)) in got
    assert ("121600", "TPE_Ground", Decimal("121.6"),
            datetime(2026, 11, 11, 1, 30, 15, tzinfo=UTC)) in got
    assert ("121700", "TPE_Ground", Decimal("121.7"),
            datetime(2026, 11, 11, 1, 30, 15, tzinfo=UTC)) in got
    assert ("4856125", "青雲", Decimal("485.6125"),
            datetime(2026, 11, 11, 1, 30, 15, tzinfo=UTC)) in got
    assert all(c.source_type == "airband" for c in r.candidates)
    assert len(r.candidates) == 6


def test_bad_freq_dir_and_legacy_nesting(tmp_path):
    mk(tmp_path, "11810/2026/11/11/TSA_Tower_20261111_013015.mp3")
    mk(tmp_path, "11810a/2026/11/11/TSA_Tower_20261111_013015.mp3")
    mk(tmp_path, "new/2026/11/04/twr_20261104_093015.mp3")
    r = run(tmp_path)
    assert [c.channel_key for c in r.candidates] == ["twr"]
    assert r.candidates[0].source_type == "ymd_channel_time"
    assert sorted(e.reason for e in r.errors) == [BAD_FREQ_DIR, BAD_FREQ_DIR]


def test_airband_scan_timezone_argument(tmp_path):
    mk(tmp_path, "118100/2026/11/11/TSA_Tower_20261111_013015.mp3")
    ch = {"118100": ChannelInfo(uuid.uuid4(), "118100", True)}
    r = scan([tmp_path], known_source=never_known, channel_lookup=ch.get, now=NOW,
             import_timezone="Asia/Taipei")
    assert r.errors == []
    assert r.candidates[0].started_at == datetime(2026, 11, 10, 17, 30, 15, tzinfo=UTC)
    assert r.candidates[0].source_type == "airband"


def test_source_files_untouched(tmp_path):
    for rel in ["2026/11/04/twr_20261104_093015.mp3", "2026/11/04/zzz_20261104_093015.mp3",
                "2026/11/04/abc.mp3", "2026/11/04/x.part"]:
        mk(tmp_path, rel)
    before = snapshot(tmp_path)
    run(tmp_path)
    assert snapshot(tmp_path) == before


# --- 真 PostgreSQL：唯讀 adapter ---------------------------------------------
def test_db_adapters_pg(db_session, tmp_path):
    from datetime import UTC, datetime

    from api.app.models import Channel, Recording
    from worker.importer.scanner import db_channel_lookup, db_known_source

    on = Channel(channel_key="pgon", name="on", is_active=True)
    off = Channel(channel_key="pgoff", name="off", is_active=False)
    db_session.add_all([on, off])
    db_session.flush()
    p = mk(tmp_path, "2026/11/04/pgon_20261104_093015.mp3")
    st = p.stat()
    mt = datetime.fromtimestamp(st.st_mtime, tz=UTC)
    db_session.add(Recording(channel_id=on.id, source_path=str(p), file_size=st.st_size,
                             file_mtime=mt, content_hash="a" * 64, storage_key="k",
                             started_at=datetime(2026, 11, 4, 1, 30, 15, tzinfo=UTC),
                             ended_at=datetime(2026, 11, 4, 1, 30, 20, tzinfo=UTC),
                             duration_ms=5000, status="imported"))
    db_session.flush()
    mk(tmp_path, "2026/11/04/pgoff_20261104_093015.mp3")
    mk(tmp_path, "2026/11/04/pgon_20261104_100000.mp3")
    r = scan([tmp_path], known_source=db_known_source(db_session),
             channel_lookup=db_channel_lookup(db_session), now=NOW)
    assert r.skipped_known == [str(p)]  # T-014 快速 skip
    assert [c.path.endswith("pgon_20261104_100000.mp3") for c in r.candidates] == [True]
    assert [e.reason for e in r.errors] == [CHANNEL_INACTIVE]
