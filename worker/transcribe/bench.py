"""轉錄速度量測（TK-57）。只讀音檔，不寫資料庫。"""

from __future__ import annotations

import os
from pathlib import Path

from worker.config import transcribe_target_from_env
from worker.importer.ingest import probe_duration_ms
from worker.transcribe.engine import build_engine

AUDIO_SUFFIXES = {".mp3", ".wav", ".m4a", ".flac", ".ogg", ".opus"}
DEFAULT_SAMPLE = Path(__file__).resolve().parents[2] / "deploy" / "stt-selftest.mp3"


class BenchUsage(Exception):
    """參數或樣本路徑不對。結束碼 2。"""


def resolve_target(model: str | None) -> tuple[str, str | None]:
    """沒指定，或指定的名稱與環境相同時，沿用 TRANSCRIBE_MODEL_PATH。"""
    env_name = os.environ.get("TRANSCRIBE_MODEL", "small").strip() or "small"
    if model is None or model == env_name:
        return transcribe_target_from_env()
    root = os.environ.get("MODEL_DIR", "").strip()
    return model, root or None


def collect_samples(samples: str | None) -> list[Path]:
    if samples is None:
        if not DEFAULT_SAMPLE.is_file():
            raise BenchUsage("找不到預設樣本 deploy/stt-selftest.mp3")
        return [DEFAULT_SAMPLE]
    path = Path(samples)
    if path.is_file():
        return [path]
    if not path.is_dir():
        raise BenchUsage("樣本路徑不存在")
    files = sorted(
        item for item in path.iterdir()
        if item.is_file() and item.suffix.lower() in AUDIO_SUFFIXES
    )
    if not files:
        raise BenchUsage("樣本目錄沒有音檔")
    return files


def measure_file(path: Path, engine, probe, clock) -> dict:
    duration_ms = probe(str(path))
    if duration_ms < 0:
        raise RuntimeError("音訊長度不正確")
    started = clock()
    engine.transcribe(str(path))
    elapsed = max(0.0, clock() - started)
    audio = duration_ms / 1000
    rtf = None if audio <= 0 else elapsed / audio
    return {
        "name": path.name,
        "audio_seconds": audio,
        "processing_seconds": elapsed,
        "rtf": rtf,
    }


def run_bench(paths: list[Path], engine, probe, clock) -> dict:
    files = [measure_file(path, engine, probe, clock) for path in paths]
    audio = sum(item["audio_seconds"] for item in files)
    processing = sum(item["processing_seconds"] for item in files)
    average = None if audio <= 0 else processing / audio
    return {
        "files": files,
        "audio_seconds": audio,
        "processing_seconds": processing,
        "rtf": average,
    }


def format_report(report: dict) -> str:
    lines = []
    for item in report["files"]:
        lines.append(
            f"{item['name']} audio_s={item['audio_seconds']:.3f} "
            f"processing_s={item['processing_seconds']:.3f} rtf={_rtf(item['rtf'])}"
        )
    lines.append(
        f"average audio_s={report['audio_seconds']:.3f} "
        f"processing_s={report['processing_seconds']:.3f} rtf={_rtf(report['rtf'])}"
    )
    return "\n".join(lines)


def _rtf(value: float | None) -> str:
    if value is None:
        return "null"
    return f"{value:.3f}"


def bench_command(model: str | None, samples: str | None) -> int:
    import sys
    import time

    try:
        paths = collect_samples(samples)
        target, download = resolve_target(model)
        engine_name = os.environ.get("TRANSCRIBE_ENGINE", "faster_whisper")
        engine = build_engine(engine_name, target, download_root=download)
        report = run_bench(paths, engine, probe_duration_ms, time.monotonic)
    except BenchUsage as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except Exception as exc:
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    print(format_report(report))
    return 0
