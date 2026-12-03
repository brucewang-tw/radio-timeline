"""T-081：近 7 天真實錄音可估算；跨度不足標示樣本不足。容量欄位唯讀。"""

import json
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import delete, select

from api.app.capacity import estimate, format_report
from api.app.models import Channel, Recording, Transcription, TranscriptionSegment
from api.tests.factory import channel, recording
from worker.__main__ import main

NOW = datetime(2026, 6, 8, tzinfo=UTC)
DISK = (100_000_000, 40_000_000)
FILE_BYTES = 8_000_000
DURATION_MS = 8_000_000
AUTH = {"X-Remote-User": "admin"}


def _wipe(session) -> None:
    session.execute(delete(TranscriptionSegment))
    session.execute(delete(Transcription))
    session.execute(delete(Recording))
    session.flush()


def _channel(session, key: str) -> Channel:
    found = session.scalar(select(Channel).where(Channel.channel_key == key))
    if found is not None:
        return found
    return channel(session, key=key)


def _audio(root, key: str) -> None:
    path = root / key
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * FILE_BYTES)


def _rec(session, ch, root, key: str, started, *, is_test=False, on_disk=True):
    rec, _row = recording(session, ch, ago=timedelta(days=30), dur_ms=DURATION_MS, is_test=is_test)
    rec.storage_key = key
    rec.started_at = started
    rec.duration_ms = DURATION_MS
    rec.file_size = FILE_BYTES
    rec.is_test = is_test
    if on_disk:
        _audio(root, key)
    session.flush()
    return rec


def test_T081_seven_day_sample_and_cli_text(db_session, tmp_path) -> None:
    _wipe(db_session)
    twr = _channel(db_session, "twr")
    app = _channel(db_session, "app")
    twr.name = "塔臺"
    app.name = "機坪"
    db_session.flush()
    _rec(db_session, twr, tmp_path, "twr/old.mp3", NOW - timedelta(days=7))
    _rec(db_session, app, tmp_path, "app/new.mp3", NOW - timedelta(hours=1))
    _rec(db_session, twr, tmp_path, "twr/demo.mp3", NOW - timedelta(days=1), is_test=True)
    commits = []
    db_session.commit = lambda: commits.append(1)  # type: ignore[method-assign]
    report = estimate(
        db_session, str(tmp_path), retention_days=14, days=7, now=NOW, disk=DISK,
    )
    assert commits == []
    assert report["sample_sufficient"] is True
    assert report["span_days"] == 7.0
    assert report["daily_mb"] == 2.29
    assert report["channels"] == [
        {"channel_key": "app", "name": "機坪", "daily_mb": 1.14},
        {"channel_key": "twr", "name": "塔臺", "daily_mb": 1.14},
    ]
    assert report["estimated_total_mb"] == 32.06
    assert report["current_audio_bytes"] == 16_000_000
    assert report["projected_disk_used_pct"] == 56.1
    assert report["over_threshold"] is False
    assert report["days_to_threshold"] == 19.7
    text = format_report(report)
    assert text == "\n".join([
        "樣本：近 7 天，跨度 7.00 天",
        "每頻道每日 MB：",
        "  app 機坪 1.14",
        "  twr 塔臺 1.14",
        "總計每日 MB：2.29",
        "保留 14 天推算音訊：32.06 MB（0.032 GB）",
        "推算磁碟占比：56.1%",
        "距離 85%：尚餘 19.7 天",
    ])
    assert str(twr.id) not in text and str(app.id) not in text


def test_T081_short_span_is_insufficient(db_session, tmp_path) -> None:
    _wipe(db_session)
    twr = _channel(db_session, "twr")
    _rec(db_session, twr, tmp_path, "twr/recent.mp3", NOW - timedelta(days=2))
    report = estimate(
        db_session, str(tmp_path), retention_days=14, days=7, now=NOW, disk=DISK,
    )
    assert report["sample_sufficient"] is False
    assert report["span_days"] == 2.0
    text = format_report(report)
    assert text.startswith("樣本不足")
    assert "跨度為 2.00 天" in text


def test_T081_no_real_recordings_is_insufficient(db_session, tmp_path) -> None:
    _wipe(db_session)
    report = estimate(
        db_session, str(tmp_path), retention_days=14, days=7, now=NOW, disk=DISK,
    )
    assert report["sample_sufficient"] is False
    assert report["daily_mb"] == 0
    assert "樣本不足" in format_report(report)
    assert "每日增量為 0" in format_report(report)


def test_T081_missing_file_uses_readable_bitrate(db_session, tmp_path) -> None:
    _wipe(db_session)
    twr = _channel(db_session, "twr")
    _rec(db_session, twr, tmp_path, "twr/kept.mp3", NOW - timedelta(days=7))
    _rec(db_session, twr, tmp_path, "twr/gone.mp3", NOW - timedelta(hours=1), on_disk=False)
    report = estimate(
        db_session, str(tmp_path), retention_days=14, days=7, now=NOW, disk=DISK,
    )
    assert report["sample_sufficient"] is True
    assert report["used_bitrate_estimate"] is True
    assert report["daily_mb"] == 2.29
    assert "平均位元率" in format_report(report)


def test_T081_disk_already_at_threshold(db_session, tmp_path) -> None:
    _wipe(db_session)
    twr = _channel(db_session, "twr")
    _rec(db_session, twr, tmp_path, "twr/old.mp3", NOW - timedelta(days=7))
    _rec(db_session, twr, tmp_path, "twr/new.mp3", NOW - timedelta(hours=1))
    report = estimate(
        db_session, str(tmp_path), retention_days=14, days=7, now=NOW,
        disk=(100_000_000, 90_000_000),
    )
    assert report["over_threshold"] is True
    assert report["days_to_threshold"] is None
    assert "目前已達或超過 85%" in format_report(report)


def test_T081_retention_api_is_readonly(client, db_session, tmp_path, monkeypatch) -> None:
    _wipe(db_session)
    twr = _channel(db_session, "twr")
    app = _channel(db_session, "app")
    twr.name = "塔臺"
    app.name = "機坪"
    db_session.flush()
    _rec(db_session, twr, tmp_path, "twr/old.mp3", NOW - timedelta(days=7))
    _rec(db_session, app, tmp_path, "app/new.mp3", NOW - timedelta(hours=1))

    class Frozen(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW

    monkeypatch.setattr("api.app.capacity.datetime", Frozen)
    monkeypatch.setattr("api.app.capacity.disk_snapshot", lambda _path: DISK)
    monkeypatch.setattr("api.app.routes.admin.settings.storage_root", lambda: str(tmp_path))
    response = client.get("/api/admin/settings/retention", headers=AUTH)
    assert response.status_code == 200
    body = response.json()
    assert body["retention_days"] == 14
    assert body["min"] == 1 and body["max"] == 365
    estimate_body = body["capacity_estimate"]
    assert estimate_body["sample_sufficient"] is True
    assert estimate_body["daily_mb"] == 2.29
    assert estimate_body["estimated_total_mb"] == 32.06
    assert estimate_body["projected_disk_used_pct"] == 56.1
    assert estimate_body["over_threshold"] is False
    assert estimate_body["disk_total_bytes"] == DISK[0]
    assert estimate_body["disk_used_bytes"] == DISK[1]
    dumped = json.dumps(estimate_body)
    assert str(twr.id) not in dumped and str(app.id) not in dumped

    rejected = client.put(
        "/api/admin/settings/retention",
        headers=AUTH,
        json={"retention_days": 14, "capacity_estimate": {"daily_mb": 1}},
    )
    assert rejected.status_code == 400
    assert db_session.get(Channel, twr.id) is not None


def test_capacity_cli_rejects_bad_days() -> None:
    assert main(["capacity", "--days", "0"]) == 2
    assert main(["capacity", "--days", "-3"]) == 2
    with pytest.raises(SystemExit) as caught:
        main(["capacity", "--days"])
    assert caught.value.code == 2
