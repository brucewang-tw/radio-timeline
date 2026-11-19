"""faster-whisper 本機實作（CPU、int8、language=zh）。"""

from __future__ import annotations

import threading
from pathlib import Path

from worker.transcribe.engine import (
    RawSegment,
    RawTranscript,
    RawWord,
    TranscriptionEngine,
    TranscriptionError,
)


def _engine_name(model: str) -> str:
    """本機目錄只用最後一段，避免完整路徑超出 transcriptions.engine（64）。"""
    label = model.strip()
    if "/" in label or label.startswith("."):
        label = Path(label).name or label
    return f"faster-whisper:{label}"[:64]


class FasterWhisperEngine(TranscriptionEngine):
    def __init__(self, model: str = "small", device: str = "cpu", compute_type: str = "int8",
                 language: str = "zh", cpu_threads: int = 0, download_root: str | None = None):
        self.model_name = model
        self.name = _engine_name(model)
        self._device, self._compute_type = device, compute_type
        self._language, self._cpu_threads = language, cpu_threads
        self._download_root = download_root
        self._model = None
        self._lock = threading.Lock()

    def _load(self):
        with self._lock:
            if self._model is None:
                try:
                    from faster_whisper import WhisperModel

                    self._model = WhisperModel(
                        self.model_name, device=self._device, compute_type=self._compute_type,
                        cpu_threads=self._cpu_threads, download_root=self._download_root)
                except Exception as e:  # noqa: BLE001
                    raise TranscriptionError(f"模型載入失敗: {e}") from e
        return self._model

    def transcribe(self, path: str) -> RawTranscript:
        model = self._load()
        try:
            seg_iter, info = model.transcribe(
                path, language=self._language, word_timestamps=True, beam_size=5,
                vad_filter=True, condition_on_previous_text=False)
            segments = [
                RawSegment(
                    start=float(s.start), end=float(s.end), text=s.text.strip(),
                    words=[RawWord(float(w.start), float(w.end), w.word, w.probability)
                           for w in (s.words or [])])
                for s in seg_iter  # generator：實際解碼在此發生
            ]
        except Exception as e:  # noqa: BLE001
            raise TranscriptionError(f"轉錄失敗: {e}") from e
        segments = [s for s in segments if s.text]  # 空白 segment 丟棄
        return RawTranscript(engine=self.name, language=info.language,
                             duration=float(info.duration), segments=segments)
