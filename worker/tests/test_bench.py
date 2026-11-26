"""T-080：bench 量 RTF，不寫資料庫。"""

from pathlib import Path

import pytest

from worker.__main__ import main
from worker.transcribe.bench import resolve_target


class _Engine:
    def transcribe(self, path: str) -> None:
        return None


def test_T080_bench_reports_rtf_without_database(monkeypatch, tmp_path, capsys):
    (tmp_path / "a.mp3").write_bytes(b"a")
    (tmp_path / "b.wav").write_bytes(b"b")
    (tmp_path / "note.txt").write_text("skip", encoding="utf-8")
    monkeypatch.setattr("worker.transcribe.bench.build_engine", lambda *args, **kwargs: _Engine())
    monkeypatch.setattr("worker.transcribe.bench.probe_duration_ms", lambda path: 2000)
    ticks = iter([10.0, 10.5, 20.0, 21.0])
    monkeypatch.setattr("time.monotonic", lambda: next(ticks))

    def refuse_db(*_args, **_kwargs):
        raise AssertionError("bench 不應開啟資料庫")

    monkeypatch.setattr("sqlalchemy.create_engine", refuse_db)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    code = main(["bench", "--samples", str(tmp_path), "--model", "small"])
    out = capsys.readouterr().out
    assert code == 0
    assert "a.mp3 audio_s=2.000 processing_s=0.500 rtf=0.250" in out
    assert "b.wav audio_s=2.000 processing_s=1.000 rtf=0.500" in out
    assert "average audio_s=4.000 processing_s=1.500 rtf=0.375" in out


def test_T080_missing_samples_exit_2(capsys) -> None:
    code = main(["bench", "--samples", "/tmp/radio-bench-missing"])
    assert code == 2
    assert "不存在" in capsys.readouterr().err


def test_bench_uses_offline_model_unless_name_differs(monkeypatch) -> None:
    monkeypatch.setenv("TRANSCRIBE_MODEL", "small")
    monkeypatch.setenv("TRANSCRIBE_MODEL_PATH", "/models/faster-whisper-small")
    monkeypatch.delenv("MODEL_DIR", raising=False)
    assert resolve_target(None) == ("/models/faster-whisper-small", None)
    assert resolve_target("small") == ("/models/faster-whisper-small", None)
    assert resolve_target("medium") == ("medium", None)


def test_bench_usage_error_from_argparse() -> None:
    with pytest.raises(SystemExit) as caught:
        main(["bench", "--model"])
    assert caught.value.code == 2


def test_collect_skips_non_audio(tmp_path: Path) -> None:
    from worker.transcribe.bench import collect_samples

    (tmp_path / "keep.mp3").write_bytes(b"a")
    (tmp_path / "skip.txt").write_text("x", encoding="utf-8")
    found = collect_samples(str(tmp_path))
    assert [item.name for item in found] == ["keep.mp3"]
