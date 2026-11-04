from datetime import UTC, datetime

import pytest

from worker.importer.parser import (
    BAD_FILENAME,
    DIR_DATE_MISMATCH,
    INVALID_TIMESTAMP,
    ParsedFile,
    ParseError,
    parse,
)


def test_T036_parse_taipei_to_utc():
    r = parse("/audio/2026/11/04/twr_20261104_093015.mp3")
    assert isinstance(r, ParsedFile)
    assert r.channel_key == "twr"
    assert r.started_at == datetime(2026, 11, 4, 1, 30, 15, tzinfo=UTC)
    assert r.started_at.isoformat().replace("+00:00", "Z") == "2026-11-04T01:30:15Z"
    assert r.warnings == ()
    assert r.source_type == "ymd_channel_time"


def test_T036_midnight_crosses_utc_date():
    r = parse("/audio/2026/11/04/145mhz_20261104_003000.mp3")
    assert r.started_at == datetime(2026, 11, 3, 16, 30, tzinfo=UTC)
    assert r.warnings == ()  # 目錄日期以 Asia/Taipei 比對


@pytest.mark.parametrize(
    "name",
    ["abc.mp3", "twr-20261104.mp3", "twr_20261104_093015.wav", "twr_2026114_093015.mp3",
     "a" * 33 + "_20261104_093015.mp3", "tw r_20261104_093015.mp3", "_20261104_093015.mp3",
     "twr_20261104_093015.mp3.part"],
)
def test_T038_bad_filename(name):
    r = parse(f"/audio/2026/11/04/{name}")
    assert isinstance(r, ParseError) and r.reason == BAD_FILENAME


@pytest.mark.parametrize(
    "name", ["twr_20261332_256000.mp3", "twr_20261104_256000.mp3", "twr_20260230_120000.mp3",
             "twr_20261104_126000.mp3"]
)
def test_T039_invalid_timestamp(name):
    r = parse(f"/audio/2026/11/04/{name}")
    assert isinstance(r, ParseError) and r.reason == INVALID_TIMESTAMP


def test_T040_R01_dir_date_mismatch_is_warning_only():
    r = parse("/audio/2026/11/03/twr_20261104_093015.mp3")
    assert isinstance(r, ParsedFile)  # 以檔名為準照常匯入
    assert r.warnings == (DIR_DATE_MISMATCH,)
    assert r.started_at == datetime(2026, 11, 4, 1, 30, 15, tzinfo=UTC)


def test_T040_non_date_dir_no_warning():
    r = parse("/mnt/other/twr_20261104_093015.mp3")
    assert isinstance(r, ParsedFile) and r.warnings == ()


@pytest.mark.parametrize("name", ["TWR_20261104_093015.mp3", "TwR_20261104_093015.MP3"])
def test_T042_uppercase_key_lowered(name):
    r = parse(f"/audio/2026/11/04/{name}")
    assert isinstance(r, ParsedFile) and r.channel_key == "twr"


def test_unknown_source_type_raises():
    with pytest.raises(ValueError):
        parse("x.mp3", source_type="rtlsdr_airband")
