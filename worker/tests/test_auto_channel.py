"""TK-44：掃描時自動建立頻道。"""

import os
import time
from decimal import Decimal

from sqlalchemy import func, select

from api.app.models import AuditLog, Channel, Recording
from worker.importer.channels import ensure_channel
from worker.importer.dedupe import decide_all
from worker.importer.ingest import import_one
from worker.importer.parser import parse
from worker.importer.scanner import (
    CHANNEL_INACTIVE,
    db_channel_lookup,
    db_known_source,
    scan,
)
from worker.tests.audio import make_mp3

NOW = time.time()


def _age(path, age=600):
    os.utime(path, (NOW - age, NOW - age))
    return path


def _touch(root, rel, data=b"ID3data"):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return _age(path)


def _scan(session, root):
    return scan(
        [root],
        known_source=db_known_source(session),
        channel_lookup=db_channel_lookup(session),
        now=NOW,
    )


def _channel(session, key):
    return session.scalar(select(Channel).where(Channel.channel_key == key))


def _creates(session, channel_id):
    return session.scalars(
        select(AuditLog).where(
            AuditLog.action == "channel.create",
            AuditLog.target_id == str(channel_id),
        )
    ).all()


def test_T017_missing_channel_is_created_and_imported(db_session, tmp_path):
    src, store = tmp_path / "audio", tmp_path / "store"
    _age(make_mp3(src / "2026/11/04/t017a_20261104_093015.mp3", freq=440))
    _age(make_mp3(src / "2026/11/04/t017a_20261104_100000.mp3", freq=880))
    before = db_session.scalar(select(func.max(Channel.sort_order)))
    sr = _scan(db_session, src)
    assert [c.channel_key for c in sr.candidates] == ["t017a", "t017a"]
    assert sr.errors == []
    ch = _channel(db_session, "t017a")
    assert ch.is_active is True
    assert ch.name == "t017a"
    assert ch.frequency_mhz is None
    assert ch.sort_order == (0 if before is None else int(before)) + 1
    logs = _creates(db_session, ch.id)
    assert len(logs) == 1 and logs[0].actor == "system"
    assert logs[0].summary["before"] is None
    assert logs[0].summary["after"]["channel_key"] == "t017a"
    assert logs[0].summary["after"]["is_active"] is True
    dd = decide_all(db_session, sr.candidates)
    db_session.commit()
    imported = [import_one(db_session, d, store) for d in dd.of("new")]
    assert [r.kind for r in imported] == ["imported", "imported"]
    recs = db_session.scalars(select(Recording).where(Recording.channel_id == ch.id)).all()
    assert len(recs) == 2
    assert {r.source_type for r in recs} == {"ymd_channel_time"}


def test_T048_same_template_on_two_frequencies(db_session, tmp_path):
    root = tmp_path / "audio"
    for freq in ("999001", "999002"):
        _touch(root, f"{freq}/2026/11/11/TPE_Ground_20261111_013015.mp3")
    sr = _scan(db_session, root)
    assert sr.errors == []
    assert [c.channel_key for c in sr.candidates] == ["999001", "999002"]
    rows = [_channel(db_session, key) for key in ("999001", "999002")]
    assert [r.name for r in rows] == ["TPE_Ground", "TPE_Ground"]
    assert rows[0].frequency_mhz == Decimal("999.001")
    assert rows[1].frequency_mhz == Decimal("999.002")
    assert rows[0].is_active and rows[1].is_active
    assert rows[1].sort_order == rows[0].sort_order + 1
    assert len(_creates(db_session, rows[0].id)) == 1
    assert _creates(db_session, rows[0].id)[0].actor == "system"


def test_T049_second_scan_does_not_create_or_rename(db_session, tmp_path):
    root = tmp_path / "audio"
    _touch(root, "999003/2026/11/11/TSA_Tower_20261111_013015.mp3")
    first = _scan(db_session, root)
    assert [c.channel_key for c in first.candidates] == ["999003"]
    ch = _channel(db_session, "999003")
    assert ch.name == "TSA_Tower"
    assert ch.frequency_mhz == Decimal("999.003")
    assert ch.is_active is True
    assert len(_creates(db_session, ch.id)) == 1
    assert _creates(db_session, ch.id)[0].actor == "system"

    _touch(root, "999003/2026/11/11/OtherTower_20261111_020000.mp3")
    second = _scan(db_session, root)
    assert [c.channel_key for c in second.candidates] == ["999003", "999003"]
    db_session.refresh(ch)
    assert ch.name == "TSA_Tower"
    assert ch.frequency_mhz == Decimal("999.003")
    assert len(_creates(db_session, ch.id)) == 1

    ch.name = "自訂"
    ch.frequency_mhz = Decimal("1.0000")
    ch.sort_order = 99
    db_session.commit()
    _touch(root, "999003/2026/11/11/Third_20261111_030000.mp3")
    third = _scan(db_session, root)
    assert [c.channel_key for c in third.candidates] == ["999003", "999003", "999003"]
    db_session.refresh(ch)
    assert ch.name == "自訂"
    assert ch.frequency_mhz == Decimal("1.0000")
    assert ch.sort_order == 99
    assert ch.is_active is True


def test_T050_inactive_channel_is_not_revived(db_session, tmp_path):
    root = tmp_path / "audio"
    _touch(root, "2026/11/04/t050a_20261104_093015.mp3")
    _scan(db_session, root)
    ch = _channel(db_session, "t050a")
    ch.is_active = False
    db_session.commit()
    _touch(root, "2026/11/04/t050a_20261104_100000.mp3")
    again = _scan(db_session, root)
    assert again.candidates == []
    assert [e.reason for e in again.errors] == [CHANNEL_INACTIVE, CHANNEL_INACTIVE]
    db_session.refresh(ch)
    assert ch.is_active is False
    assert ch.name == "t050a"
    assert len(_creates(db_session, ch.id)) == 1


def test_channel_kept_when_later_audio_is_invalid(db_session, tmp_path):
    src, store = tmp_path / "audio", tmp_path / "store"
    _touch(src, "2026/11/04/tkeep_20261104_093015.mp3", b"not-audio")
    sr = _scan(db_session, src)
    assert [c.channel_key for c in sr.candidates] == ["tkeep"]
    ch_id = _channel(db_session, "tkeep").id
    dd = decide_all(db_session, sr.candidates)
    db_session.commit()
    [result] = [import_one(db_session, d, store) for d in dd.of("new")]
    assert result.kind == "error" and result.reason == "INVALID_AUDIO"
    db_session.rollback()
    ch = db_session.get(Channel, ch_id)
    assert ch is not None and ch.is_active is True and ch.name == "tkeep"
    kept = db_session.scalar(
        select(func.count()).select_from(Recording).where(Recording.channel_id == ch_id)
    )
    assert kept == 0


def test_unique_conflict_reloads_without_second_audit(db_session, monkeypatch):
    import worker.importer.channels as channels

    parsed = parse("/audio/2026/11/04/trace_20261104_093015.mp3")
    first = ensure_channel(db_session, parsed)
    real_get = channels._get
    calls = {"n": 0}

    def fake_get(session, key):
        calls["n"] += 1
        if calls["n"] == 1:
            return None
        return real_get(session, key)

    monkeypatch.setattr(channels, "_get", fake_get)
    second = ensure_channel(db_session, parsed)
    assert second.id == first.id
    assert calls["n"] >= 2
    assert len(_creates(db_session, first.id)) == 1
    assert _channel(db_session, "trace").name == "trace"
