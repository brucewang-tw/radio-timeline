import os
import time
from datetime import UTC, datetime, timedelta

import pytest

from api.app.models import Channel, Recording
from worker.importer.dedupe import DUPLICATE_TIMESTAMP, decide_all, sha256_file
from worker.importer.scanner import db_channel_lookup, db_known_source, scan

NOW = time.time()
T0 = datetime(2026, 11, 4, 1, 30, 15, tzinfo=UTC)


def mk(root, rel, data):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    os.utime(p, (NOW - 600, NOW - 600))
    return p


@pytest.fixture
def ch(db_session):
    c = Channel(channel_key="ddp", name="dedupe", is_active=True)
    db_session.add(c)
    db_session.flush()
    return c


def add_rec(s, ch, path, data, started=T0):
    st = os.stat(path)
    r = Recording(channel_id=ch.id, source_path=str(path), file_size=st.st_size,
                  file_mtime=datetime.fromtimestamp(st.st_mtime, tz=UTC),
                  content_hash=sha256_file(str(path)), storage_key=f"k/{data!r}",
                  started_at=started, ended_at=started + timedelta(seconds=5),
                  duration_ms=5000, status="imported")
    s.add(r)
    s.flush()
    return r


def round_(s, root):
    sr = scan([root], known_source=db_known_source(s), channel_lookup=db_channel_lookup(s),
              now=NOW)
    return sr, decide_all(s, sr.candidates)


def test_new_file(db_session, ch, tmp_path):
    mk(tmp_path, "2026/11/04/ddp_20261104_093015.mp3", b"A")
    _, d = round_(db_session, tmp_path)
    assert [x.kind for x in d.decisions] == ["new"] and d.errors == []
    assert d.decisions[0].content_hash == sha256_file(d.decisions[0].candidate.path)


def test_T014_rescan_same_file_skip(db_session, ch, tmp_path):
    p = mk(tmp_path, "2026/11/04/ddp_20261104_093015.mp3", b"A")
    add_rec(db_session, ch, p, b"A")
    sr, d = round_(db_session, tmp_path)
    assert sr.skipped_known == [str(p)] and d.decisions == []  # 快速 skip
    os.utime(p, (NOW - 300, NOW - 300))  # mtime 變了但內容相同 → hash skip
    sr, d = round_(db_session, tmp_path)
    assert [x.kind for x in d.decisions] == ["skip"] and d.errors == []
    assert db_session.query(Recording).count() == 1


def test_T015_same_content_new_path_updates_source_path(db_session, ch, tmp_path):
    old = mk(tmp_path / "old", "ddp_20261104_093015.mp3", b"A")
    rec = add_rec(db_session, ch, old, b"A")
    storage_before = rec.storage_key
    new = mk(tmp_path / "new", "2026/11/04/ddp_20261104_093015.mp3", b"A")
    old.unlink()
    _, d = round_(db_session, tmp_path)
    assert [x.kind for x in d.decisions] == ["update_path"]
    assert d.decisions[0].recording_id == rec.id
    db_session.expire_all()
    r = db_session.get(Recording, rec.id)
    assert r.source_path == str(new) and r.storage_key == storage_before
    st = os.stat(new)
    assert r.file_size == st.st_size
    assert r.file_mtime == datetime.fromtimestamp(st.st_mtime, tz=UTC)
    sr, d = round_(db_session, tmp_path)  # 下一輪走快速 skip，不再算 hash
    assert sr.skipped_known == [str(new)] and d.decisions == []


def test_T043_R02_same_slot_different_content(db_session, ch, tmp_path):
    a = mk(tmp_path / "a", "2026/11/04/ddp_20261104_093015.mp3", b"A")
    add_rec(db_session, ch, a, b"A")
    b = mk(tmp_path / "b", "2026/11/04/ddp_20261104_093015.mp3", b"B-different")
    _, d = round_(db_session, tmp_path)
    errs = [x for x in d.decisions if x.kind == "error"]
    assert [(x.candidate.path, x.reason) for x in errs] == [(str(b), DUPLICATE_TIMESTAMP)]
    assert [(e.path, e.reason) for e in d.errors] == [(str(b), DUPLICATE_TIMESTAMP)]
    assert db_session.query(Recording).count() == 1  # 不匯入


def test_T043_same_round_two_files_same_slot(db_session, ch, tmp_path):
    mk(tmp_path / "a", "2026/11/04/ddp_20261104_093015.mp3", b"A")
    mk(tmp_path / "b", "2026/11/04/ddp_20261104_093015.mp3", b"B")
    _, d = round_(db_session, tmp_path)
    assert [x.kind for x in d.decisions] == ["new", "error"]
    assert d.decisions[1].reason == DUPLICATE_TIMESTAMP


def test_same_round_same_content_twice(db_session, ch, tmp_path):
    mk(tmp_path / "a", "2026/11/04/ddp_20261104_093015.mp3", b"A")
    mk(tmp_path / "b", "2026/11/04/ddp_20261104_093015.mp3", b"A")
    _, d = round_(db_session, tmp_path)
    assert [x.kind for x in d.decisions] == ["new", "skip"] and d.errors == []


def test_error_logged_once_per_path_reason(db_session, ch, tmp_path):
    a = mk(tmp_path / "a", "2026/11/04/ddp_20261104_093015.mp3", b"A")
    add_rec(db_session, ch, a, b"A")
    mk(tmp_path / "b", "2026/11/04/ddp_20261104_093015.mp3", b"B")
    sr = scan([tmp_path], known_source=db_known_source(db_session),
              channel_lookup=db_channel_lookup(db_session), now=NOW)
    d = decide_all(db_session, sr.candidates + sr.candidates)
    assert len(d.errors) == 1


def test_storage_and_source_untouched(db_session, ch, tmp_path):
    a = mk(tmp_path / "a", "2026/11/04/ddp_20261104_093015.mp3", b"A")
    add_rec(db_session, ch, a, b"A")
    b = mk(tmp_path / "b", "2026/11/04/ddp_20261104_093015.mp3", b"B")
    round_(db_session, tmp_path)
    assert a.read_bytes() == b"A" and b.read_bytes() == b"B"
