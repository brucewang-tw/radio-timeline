from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from worker.importer.parser import (
    BAD_FILENAME,
    BAD_FREQ_DIR,
    DIR_DATE_MISMATCH,
    INVALID_TIMESTAMP,
    ParsedFile,
    ParseError,
    parse,
    parse_under_root,
)

FIXTURE = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "export"
UTC_0130 = datetime(2026, 11, 11, 1, 30, 15, tzinfo=UTC)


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


def test_ymd_ignores_import_timezone():
    r = parse("/audio/2026/11/04/twr_20261104_093015.mp3", import_timezone="UTC")
    assert isinstance(r, ParsedFile)
    assert r.source_type == "ymd_channel_time"
    assert r.started_at == datetime(2026, 11, 4, 1, 30, 15, tzinfo=UTC)
    assert r.frequency_mhz is None and r.template is None


def test_T046_airband_utc_from_fixture():
    path = FIXTURE / "118100/2026/11/11/TSA_Tower_20261111_013015.mp3"
    r = parse(path, source_type="airband")
    assert isinstance(r, ParsedFile)
    assert r.source_type == "airband"
    assert r.channel_key == "118100"
    assert r.template == "TSA_Tower"
    assert r.frequency_mhz == Decimal("118.1")
    assert r.started_at == UTC_0130
    assert r.warnings == ()


def test_T047_seven_digit_freq_and_chinese_template():
    path = FIXTURE / "4856125/2026/11/11/青雲_20261111_013015.mp3"
    r = parse(path, source_type="airband")
    assert isinstance(r, ParsedFile)
    assert r.channel_key == "4856125"
    assert r.template == "青雲"
    assert r.frequency_mhz == Decimal("485.6125")
    assert r.started_at == UTC_0130


def test_T048_same_template_two_frequencies():
    keys = {}
    for freq in ("121600", "121700"):
        path = FIXTURE / freq / "2026/11/11" / "TPE_Ground_20261111_013015.mp3"
        r = parse(path, source_type="airband")
        assert isinstance(r, ParsedFile)
        assert r.template == "TPE_Ground"
        keys[freq] = r.channel_key
        assert r.frequency_mhz == Decimal(int(freq)) / Decimal(1000)
    assert keys == {"121600": "121600", "121700": "121700"}


def test_underscore_and_chinese_template_kept():
    tower = parse(
        FIXTURE / "118100/2026/11/11/TSA_Tower_North_20261111_020000.mp3",
        source_type="airband",
    )
    mixed = parse(
        FIXTURE / "4856125/2026/11/11/青雲_塔台_20261111_033015.mp3",
        source_type="airband",
    )
    assert isinstance(tower, ParsedFile) and tower.template == "TSA_Tower_North"
    assert isinstance(mixed, ParsedFile) and mixed.template == "青雲_塔台"
    assert mixed.channel_key == "4856125"


@pytest.mark.parametrize(
    "freq,mhz",
    [("119625", "119.625"), ("4856750", "485.675")],
)
def test_frequency_scale(freq, mhz):
    r = parse(f"{freq}/2026/11/11/TSA_Tower_20261111_013015.mp3", source_type="airband")
    assert isinstance(r, ParsedFile)
    assert r.frequency_mhz == Decimal(mhz)


def test_T052_airband_dir_date_mismatch_uses_filename():
    r = parse("118100/2026/11/10/TSA_Tower_20261111_013015.mp3", source_type="airband")
    assert isinstance(r, ParsedFile)
    assert r.warnings == (DIR_DATE_MISMATCH,)
    assert r.started_at == UTC_0130
    assert r.channel_key == "118100"


def test_airband_taipei_converts_to_previous_utc_day():
    r = parse(
        "118100/2026/11/11/TSA_Tower_20261111_013015.mp3",
        source_type="airband",
        import_timezone="Asia/Taipei",
    )
    assert isinstance(r, ParsedFile)
    assert r.started_at == datetime(2026, 11, 10, 17, 30, 15, tzinfo=UTC)
    assert r.warnings == ()  # 目錄日期比對檔名的當地日期，不是 UTC 日期


@pytest.mark.parametrize("freq", ["11810", "11810000", "11810a", "abc"])
def test_bad_freq_dir(freq):
    r = parse(f"{freq}/2026/11/11/TSA_Tower_20261111_013015.mp3", source_type="airband")
    assert isinstance(r, ParseError)
    assert r.reason == BAD_FREQ_DIR
    assert r.source_type == "airband"


def test_airband_error_order_filename_before_freq_before_timestamp():
    bad_name = parse("11810/2026/11/11/nope.mp3", source_type="airband")
    assert isinstance(bad_name, ParseError) and bad_name.reason == BAD_FILENAME
    bad_freq = parse(
        "11810/2026/11/11/TSA_Tower_20261332_256000.mp3", source_type="airband",
    )
    assert isinstance(bad_freq, ParseError) and bad_freq.reason == BAD_FREQ_DIR
    bad_time = parse(
        "118100/2026/11/11/TSA_Tower_20261332_256000.mp3", source_type="airband",
    )
    assert isinstance(bad_time, ParseError) and bad_time.reason == INVALID_TIMESTAMP


def test_relative_dispatch_and_nested_legacy_filename():
    root = FIXTURE
    air = parse_under_root(
        root / "118100/2026/11/11/TSA_Tower_20261111_013015.mp3", root,
    )
    assert isinstance(air, ParsedFile) and air.source_type == "airband"
    legacy_root = root / "nested-legacy"
    legacy = parse_under_root(
        legacy_root / "new/2026/11/04/twr_20261104_093015.mp3", legacy_root,
    )
    assert isinstance(legacy, ParsedFile)
    assert legacy.source_type == "ymd_channel_time"
    assert legacy.channel_key == "twr"
    assert legacy.started_at == datetime(2026, 11, 4, 1, 30, 15, tzinfo=UTC)
    bad = parse_under_root(root / "11810/2026/11/11/TSA_Tower_20261111_013015.mp3", root)
    assert isinstance(bad, ParseError) and bad.reason == BAD_FREQ_DIR
