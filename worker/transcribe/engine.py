"""轉錄引擎抽象介面（TK-11）。

產物：RawTranscript（原始 segments + word 時間戳，秒為單位的 float），交給 TK-12 切句。
引擎只做本機推論，不得把音訊傳到外部服務。
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field


@dataclass(frozen=True)
class RawWord:
    start: float  # 秒，相對錄音起點
    end: float
    text: str
    probability: float | None = None


@dataclass(frozen=True)
class RawSegment:
    start: float
    end: float
    text: str
    words: list[RawWord] = field(default_factory=list)


@dataclass(frozen=True)
class RawTranscript:
    engine: str  # 寫入 transcriptions.engine，如 "faster-whisper:small"
    language: str | None
    duration: float | None  # 引擎回報的音長（秒）
    segments: list[RawSegment]

    @property
    def is_empty(self) -> bool:
        """無可辨識語音：沒有 segment，或所有 segment 文字皆空白。"""
        return not any(s.text.strip() for s in self.segments)


class TranscriptionError(RuntimeError):
    """引擎執行失敗（模型載入、解碼等），由 worker（TK-13）決定重試。"""


class TranscriptionEngine(ABC):
    name: str

    @abstractmethod
    def transcribe(self, path: str) -> RawTranscript: ...


ENGINE_ALIASES = {"faster_whisper": "faster_whisper", "faster-whisper": "faster_whisper",
                  "cloud": "cloud"}


def build_engine(engine: str, model: str, **kwargs) -> TranscriptionEngine:
    """依 TRANSCRIBE_ENGINE / TRANSCRIBE_MODEL 建立引擎。"""
    key = ENGINE_ALIASES.get(engine.strip().lower())
    if key == "faster_whisper":
        from worker.transcribe.faster_whisper_engine import FasterWhisperEngine

        return FasterWhisperEngine(model=model, **kwargs)
    if key == "cloud":
        raise NotImplementedError("雲端 API 引擎為備案，尚未實作（TK-11 Non-scope）")
    raise ValueError(f"未知的 TRANSCRIBE_ENGINE: {engine!r}")
