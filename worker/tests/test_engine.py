import os

import pytest

from worker.transcribe.engine import RawSegment, RawTranscript, build_engine


def test_is_empty():
    assert RawTranscript("x", "zh", 1.0, []).is_empty
    assert RawTranscript("x", "zh", 1.0, [RawSegment(0, 1, "  ")]).is_empty
    assert not RawTranscript("x", "zh", 1.0, [RawSegment(0, 1, "收到")]).is_empty


@pytest.mark.parametrize("name", ["faster_whisper", "faster-whisper", "FASTER_WHISPER"])
def test_build_faster_whisper_lazy(name):
    e = build_engine(name, "small")
    assert e.name == "faster-whisper:small" and e._model is None  # 不在建構時載入模型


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
