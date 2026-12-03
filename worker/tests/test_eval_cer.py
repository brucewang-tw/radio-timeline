"""T-082：eval-cer 的每段與整體 CER、正規化、Levenshtein。不在 CI 跑真模型。"""

import json
import os
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

import pytest

from worker.__main__ import main
from worker.eval.cer import cer_ratio, levenshtein, normalize, score_pair
from worker.eval.paths import DEFAULT_EVAL_ROOT, DEFAULT_STORAGE_ROOT, is_within, roots_overlap
from worker.importer.dedupe import Decision
from worker.importer.ingest import EVAL_SAMPLE, import_one
from worker.importer.scanner import EVAL_SAMPLE as SCAN_EVAL
from worker.importer.scanner import ChannelInfo, scan
from worker.transcribe.engine import RawSegment, RawTranscript

ROOT = Path(__file__).resolve().parents[2]


class FakeEngine:
    name = "fake:small"

    def __init__(self, mapping):
        self.mapping = mapping
        self.calls = []

    def transcribe(self, path: str) -> RawTranscript:
        self.calls.append(path)
        text = self.mapping[Path(path).name]
        return RawTranscript(self.name, "zh", 1.0, [RawSegment(0.0, 1.0, text)])


def test_normalize_strips_punct_space_and_converts_s2twp():
    assert normalize("塔台，你好！") == "塔臺你好"
    assert normalize(" 軟 體\n資訊 ") == "軟體資訊"
    assert normalize("软件，信息。") == "軟體資訊"
    assert normalize("Hello, 世界!") == "Hello世界"
    assert normalize("！！！") == ""


def test_levenshtein_character_distance():
    assert levenshtein("", "") == 0
    assert levenshtein("", "甲") == 1
    assert levenshtein("收到", "收到") == 0
    assert levenshtein("收到", "收到了") == 1
    assert levenshtein("甲乙", "乙甲") == 2
    assert levenshtein("kitten", "sitting") == 3


def test_score_pair_and_overall_ratio():
    same = score_pair("塔台，你好！", "塔台 你好")
    assert same.distance == 0 and same.ref_chars == 4 and same.cer == 0
    changed = score_pair("收到請回答", "收到請回答了")
    assert (changed.distance, changed.ref_chars, changed.cer) == (1, 5, 0.2)
    empty = score_pair("……", "")
    assert empty.ref_chars == 0 and empty.distance == 0 and empty.cer == 0
    undefined = score_pair("……", "甲")
    assert undefined.ref_chars == 0 and undefined.distance == 1 and undefined.cer is None
    assert cer_ratio(1, 9) == pytest.approx(1 / 9)
    assert cer_ratio(0, 0) == 0
    assert cer_ratio(2, 0) is None


def test_default_eval_root_does_not_overlap_storage():
    assert DEFAULT_EVAL_ROOT == "/var/lib/radio-timeline/eval"
    assert DEFAULT_STORAGE_ROOT == "/var/lib/radio-timeline/audio"
    assert not roots_overlap(Path(DEFAULT_EVAL_ROOT), Path(DEFAULT_STORAGE_ROOT))
    assert not is_within(Path(DEFAULT_EVAL_ROOT), Path(DEFAULT_STORAGE_ROOT))


def test_T082_eval_cer_reports_each_clip_and_overall(monkeypatch, tmp_path, capsys):
    root = tmp_path / "eval"
    root.mkdir()
    (root / "a.mp3").write_bytes(b"synthetic-a")
    (root / "b.mp3").write_bytes(b"synthetic-b")
    rows = [
        {"file": "a.mp3", "reference": "塔台，你好！"},
        {"file": "b.mp3", "reference": "收到請回答"},
    ]
    (root / "manifest.jsonl").write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows),
        encoding="utf-8",
    )
    engine = FakeEngine({"a.mp3": "塔台 你好", "b.mp3": "收到請回答了"})
    monkeypatch.setattr("worker.eval.command.build_engine", lambda *args, **kwargs: engine)

    def refuse_db(*_args, **_kwargs):
        raise AssertionError("eval-cer 不應開啟資料庫")

    monkeypatch.setattr("sqlalchemy.create_engine", refuse_db)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    out = tmp_path / "cer.json"
    code = main(["eval-cer", "--set", str(root), "--model", "small", "--json", str(out)])
    captured = capsys.readouterr()
    assert code == 0
    assert "a.mp3 distance=0 ref_chars=4 cer=0.0000" in captured.out
    assert "b.mp3 distance=1 ref_chars=5 cer=0.2000" in captured.out
    assert "overall distance=1 ref_chars=9 cer=0.1111 count=2 model=small" in captured.out
    assert "正式樣本以 30 段起步，目前 2 段" in captured.err
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["model"] == "small"
    assert report["count"] == 2
    assert report["distance"] == 1 and report["ref_chars"] == 9
    assert report["cer"] == pytest.approx(1 / 9)
    assert report["official_minimum"] == 30
    assert report["items"][0]["normalized_reference"] == "塔臺你好"
    assert report["items"][0]["normalized_hypothesis"] == "塔臺你好"
    assert report["items"][1]["hypothesis"] == "收到請回答了"
    assert [Path(path).name for path in engine.calls] == ["a.mp3", "b.mp3"]


def test_T082_refuses_overlapping_storage_and_paths_outside_the_set(monkeypatch, tmp_path, capsys):
    store = tmp_path / "store"
    nested = store / "eval"
    nested.mkdir(parents=True)
    (nested / "a.mp3").write_bytes(b"a")
    (nested / "manifest.jsonl").write_text(
        json.dumps({"file": "a.mp3", "reference": "甲"}) + "\n", encoding="utf-8",
    )
    monkeypatch.setenv("STORAGE_ROOT", str(store))
    called = []
    monkeypatch.setattr(
        "worker.eval.command.build_engine",
        lambda *args, **kwargs: called.append(args) or (_ for _ in ()).throw(AssertionError("x")),
    )
    code = main(["eval-cer", "--set", str(nested), "--model", "small"])
    assert code == 2 and called == []
    assert "重疊" in capsys.readouterr().err

    root = tmp_path / "separate"
    root.mkdir()
    outside = tmp_path / "outside.mp3"
    outside.write_bytes(b"SECRET-OUTSIDE")
    (root / "manifest.jsonl").write_text(
        json.dumps({"file": "../outside.mp3", "reference": "甲"}) + "\n", encoding="utf-8",
    )
    monkeypatch.setenv("STORAGE_ROOT", str(tmp_path / "other-store"))
    seen = []

    class Boom:
        def transcribe(self, path):
            seen.append(path)
            raise AssertionError("不應讀取樣本集外的檔")

    monkeypatch.setattr("worker.eval.command.build_engine", lambda *args, **kwargs: Boom())
    code = main(["eval-cer", "--set", str(root)])
    captured = capsys.readouterr()
    assert code == 2 and seen == []
    assert "SECRET-OUTSIDE" not in captured.out and "SECRET-OUTSIDE" not in captured.err


def test_T082_missing_manifest_exits_2(tmp_path, capsys):
    empty = tmp_path / "empty"
    empty.mkdir()
    assert main(["eval-cer", "--set", str(empty)]) == 2
    assert "manifest.jsonl" in capsys.readouterr().err


def test_T082_scan_and_import_skip_eval_samples(tmp_path, monkeypatch):
    eval_dir = tmp_path / "eval"
    sample = eval_dir / "118100" / "2026" / "11" / "11" / "118100_20261111_013015.mp3"
    sample.parent.mkdir(parents=True)
    sample.write_bytes(b"SECRET-AUDIO")
    stamp = time.time() - 600
    os.utime(sample, (stamp, stamp))
    monkeypatch.setenv("EVAL_ROOT", str(eval_dir))
    monkeypatch.setenv("STORAGE_ROOT", str(tmp_path / "store"))
    result = scan(
        [tmp_path],
        known_source=lambda *_args: False,
        channel_lookup=lambda _parsed: ChannelInfo(uuid.uuid4(), "118100", True),
        now=time.time(),
    )
    assert result.candidates == []
    assert any(err.reason == SCAN_EVAL for err in result.errors)

    started = datetime(2026, 11, 11, 1, 30, 15, tzinfo=UTC)
    from worker.importer.scanner import Candidate

    candidate = Candidate(str(sample), sample.stat().st_size, started, uuid.uuid4(),
                          "118100", started, "airband")
    store = tmp_path / "store"
    ingested = import_one(None, Decision("new", candidate, "a" * 64), store)
    assert ingested.kind == "error" and ingested.reason == EVAL_SAMPLE
    assert not store.exists()
    assert sample.read_bytes() == b"SECRET-AUDIO"


def test_opencc_ships_with_the_worker_extra():
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    lock = (ROOT / "uv.lock").read_text(encoding="utf-8")
    install = (ROOT / "deploy" / "install.sh").read_text(encoding="utf-8")
    upgrade = (ROOT / "deploy" / "upgrade_run.py").read_text(encoding="utf-8")
    assert 'opencc-python-reimplemented>=0.1.7' in pyproject
    assert "opencc_python_reimplemented-0.1.7-py2.py3-none-any.whl" in lock
    assert "--frozen" in install and "--no-dev" in install and "--extra worker" in install
    assert '"--extra", "worker"' in upgrade
    import opencc

    assert opencc.OpenCC("s2twp").convert("软件") == "軟體"
