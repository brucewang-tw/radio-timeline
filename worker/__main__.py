"""python -m worker {import-once|transcribe-once|purge-once|run|transcribe-sample <file>|
                    retry <transcription_id> [--force]}"""

import argparse
import json
import logging
import os
import sys
import time

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from worker.config import WorkerSettings
from worker.scheduler import build_scheduler, import_tick


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="python -m worker")
    p.add_argument("command",
                   choices=["import-once", "transcribe-once", "purge-once", "run",
                            "transcribe-sample", "retry"])
    p.add_argument("file", nargs="?", help="transcribe-sample 的檔案；retry 的 transcription id")
    p.add_argument("--force", action="store_true", help="retry 已 completed 的項目（會覆寫結果）")
    a = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if a.command == "transcribe-sample":
        if not a.file:
            p.error("transcribe-sample 需要 <file>")
        return transcribe_sample(a.file)
    cfg = WorkerSettings.from_env()
    if a.command == "retry":
        if not a.file:
            p.error("retry 需要 <transcription_id>")
        from worker.cli import retry_transcription

        r = retry_transcription(sessionmaker(create_engine(cfg.database_url)), a.file, a.force)
        print(json.dumps({"ok": r.ok, "id": a.file, "status": r.status,
                          "retry_count": r.retry_count, "message": r.message},
                         ensure_ascii=False))
        return r.code
    if a.command == "import-once":
        factory = sessionmaker(create_engine(cfg.database_url))
        out = import_tick(factory, cfg, trigger="manual")
        print(json.dumps({"job_id": str(out.job_id) if out.job_id else None,
                          "status": out.status}))
        return 0 if out.status in ("succeeded", "partial", "skipped") else 1
    if a.command == "purge-once":
        from worker.lifecycle.purge import purge_expired_audio

        factory = sessionmaker(create_engine(cfg.database_url))
        with factory() as session:
            result = purge_expired_audio(session, cfg.storage_root)
        print(json.dumps(result, ensure_ascii=False))
        return 0 if result["failed"] == 0 else 1
    if a.command == "transcribe-once":
        from worker.scheduler import build_transcription_worker

        factory = sessionmaker(create_engine(cfg.database_url))
        out = build_transcription_worker(factory, cfg).tick()
        print(json.dumps([{"id": str(o.transcription_id), "status": o.status, "error": o.error}
                          for o in out], ensure_ascii=False))
        return 0
    build_scheduler(cfg).start()
    return 0


def transcribe_sample(path: str) -> int:
    """本機轉錄單一檔案並輸出原始 segments（不碰 DB）。"""
    from dataclasses import asdict

    from worker.transcribe.engine import build_engine

    engine = build_engine(os.environ.get("TRANSCRIBE_ENGINE", "faster_whisper"),
                          os.environ.get("TRANSCRIBE_MODEL", "small"))
    t0 = time.monotonic()
    engine._load() if hasattr(engine, "_load") else None
    t1 = time.monotonic()
    raw = engine.transcribe(path)
    t2 = time.monotonic()
    out = asdict(raw) | {"is_empty": raw.is_empty,
                         "load_seconds": round(t1 - t0, 2),
                         "transcribe_seconds": round(t2 - t1, 2)}
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
