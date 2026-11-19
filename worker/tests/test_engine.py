import os

import pytest

from worker.config import transcribe_target_from_env
from worker.transcribe.engine import RawSegment, RawTranscript, build_engine


def test_is_empty():
    assert RawTranscript("x", "zh", 1.0, []).is_empty
    assert RawTranscript("x", "zh", 1.0, [RawSegment(0, 1, "  ")]).is_empty
    assert not RawTranscript("x", "zh", 1.0, [RawSegment(0, 1, "收到")]).is_empty


@pytest.mark.parametrize("name", ["faster_whisper", "faster-whisper", "FASTER_WHISPER"])
def test_build_faster_whisper_lazy(name):
    e = build_engine(name, "small")
    assert e.name == "faster-whisper:small" and e._model is None  # 不在建構時載入模型


def test_model_path_overrides_name(monkeypatch):
    path = "/var/lib/radio-timeline/models/faster-whisper-small"
    monkeypatch.setenv("TRANSCRIBE_MODEL_PATH", path)
    monkeypatch.setenv("TRANSCRIBE_MODEL", "tiny")
    monkeypatch.setenv("MODEL_DIR", "/cache")
    model, root = transcribe_target_from_env()
    assert model.endswith("faster-whisper-small")
    assert root is None
    engine = build_engine("faster_whisper", model, download_root=root)
    assert engine._model is None
    assert engine.name == "faster-whisper:faster-whisper-small"
    assert "tiny" not in engine.name


def test_blank_model_path_uses_name_and_model_dir(monkeypatch):
    monkeypatch.setenv("TRANSCRIBE_MODEL_PATH", "  ")
    monkeypatch.setenv("TRANSCRIBE_MODEL", "small")
    monkeypatch.setenv("MODEL_DIR", "/var/lib/radio-timeline/models")
    model, root = transcribe_target_from_env()
    assert model == "small"
    assert root == "/var/lib/radio-timeline/models"
    assert build_engine("faster_whisper", model, download_root=root).name == "faster-whisper:small"


def test_build_cloud_and_unknown():
    with pytest.raises(NotImplementedError):
        build_engine("cloud", "x")
    with pytest.raises(ValueError):
        build_engine("nope", "x")


SAMPLE = os.environ.get("RT_SAMPLE_MP3")


@pytest.mark.skipif(not SAMPLE, reason="設定 RT_SAMPLE_MP3 才跑真實模型")
def test_real_model_outputs_chinese():
    raw = build_engine("faster_whisper", os.environ.get("TRANSCRIBE_MODEL", "small")).transcribe(
        SAMPLE)
    assert not raw.is_empty and raw.language == "zh"
    assert any("\u4e00" <= ch <= "\u9fff" for s in raw.segments for ch in s.text)
    assert all(s.words and s.start < s.end for s in raw.segments)
