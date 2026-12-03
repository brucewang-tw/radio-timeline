"""python -m worker {import-once|transcribe-once|purge-once|run|transcribe-sample <file>|
                    retry <transcription_id> [--force]|test-data list|test-data purge [--yes]|
                    audio-reconcile [--apply]|alert-check|bench [--model small] [--samples DIR]|
                    capacity [--days 7]|eval-cer [--model small] [--set DIR] [--json PATH]}"""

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
                            "transcribe-sample", "retry", "test-data", "audio-reconcile",
                            "alert-check", "bench", "capacity", "eval-cer"])
    p.add_argument("file", nargs="?",
                   help="sample 檔案、retry 的 id，或 test-data 的 list／purge")
    p.add_argument("--force", action="store_true", help="retry 已 completed 的項目（會覆寫結果）")
    p.add_argument("--yes", action="store_true", help="test-data purge 時真的刪除")
    p.add_argument("--apply", action="store_true", help="audio-reconcile 時才改資料")
    p.add_argument("--model", default=None, help="bench／eval-cer 的模型名稱；省略時沿用環境")
    p.add_argument("--samples", default=None, help="bench 的樣本目錄或單一音檔")
    p.add_argument("--set", default=None, help="eval-cer 的樣本集目錄；省略時用 EVAL_ROOT")
    p.add_argument("--json", dest="json_path", default=None,
                   help="eval-cer 把結果寫入這個檔，供日後比較")
    p.add_argument("--days", default="7", help="capacity 往回看的天數，須為正整數")
    a = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if a.command == "transcribe-sample":
        if not a.file:
            p.error("transcribe-sample 需要 <file>")
        return transcribe_sample(a.file)
    if a.command == "test-data":
        return test_data_command(a.file, a.yes)
    if a.command == "audio-reconcile":
        return audio_reconcile_command(a.apply)
    if a.command == "alert-check":
        return alert_check_command()
    if a.command == "bench":
        from worker.transcribe.bench import bench_command

        return bench_command(a.model, a.samples)
    if a.command == "capacity":
        return capacity_command(a.days)
    if a.command == "eval-cer":
        from worker.eval.command import eval_cer_command

        return eval_cer_command(a.model, a.set, a.json_path)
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


def capacity_command(days_raw: str) -> int:
    """依近 N 天真實錄音估算容量。不寫資料庫。"""
    if not str(days_raw).isdigit() or int(days_raw) < 1:
        print("days 必須是正整數", file=sys.stderr)
        return 2
    try:
        cfg = WorkerSettings.from_env()
        engine = create_engine(cfg.database_url)
        try:
            factory = sessionmaker(engine)
            with factory() as session:
                from api.app.capacity import estimate, format_report
                from worker.lifecycle.purge import read_retention_days

                report = estimate(
                    session, cfg.storage_root,
                    retention_days=read_retention_days(session), days=int(days_raw),
                )
        finally:
            engine.dispose()
    except Exception as exc:
        print(type(exc).__name__, file=sys.stderr)
        return 1
    print(format_report(report))
    return 0


def alert_check_command() -> int:
    """跑一輪匯入目錄、太久沒錄音與匯入失敗檢查。磁碟仍由每 10 分鐘的行程處理。"""
    try:
        cfg = WorkerSettings.from_env()
        factory = sessionmaker(create_engine(cfg.database_url))
        from worker.alerts import alert_tick

        alert_tick(factory)
        return 0
    except Exception as exc:
        logging.getLogger("radio.alerts").warning("alert-check failed: %s", type(exc).__name__)
        return 1


def audio_reconcile_command(apply: bool) -> int:
    """列出缺檔。--apply 才改 audio_present 並寫一筆 audit。"""
    try:
        cfg = WorkerSettings.from_env()
        factory = sessionmaker(create_engine(cfg.database_url))
        from worker.lifecycle.reconcile import reconcile_missing_audio

        with factory() as session:
            result = reconcile_missing_audio(session, cfg.storage_root, apply=apply)
        print(json.dumps({"count": result["count"], "applied": result["applied"]},
                         ensure_ascii=False))
        for item in result["items"]:
            print(f"{item['channel_key']}\t{item['started_at']}\t{item['storage_key']}")
        if not apply:
            print("未加 --apply，未修改", file=sys.stderr)
        return 0
    except Exception as exc:
        logging.getLogger("radio.reconcile").exception("audio-reconcile failed")
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


def test_data_command(action: str | None, yes: bool) -> int:
    """list 與未加 --yes 的 purge 只列出。purge --yes 才刪除。結束碼 0／1／2。"""
    if action not in {"list", "purge"}:
        print("test-data 需要 list 或 purge", file=sys.stderr)
        return 2
    try:
        cfg = WorkerSettings.from_env()
        factory = sessionmaker(create_engine(cfg.database_url))
        from api.app.test_data import purge, summarize

        with factory() as session:
            if action == "list" or not yes:
                print(json.dumps(summarize(session, cfg.storage_root), ensure_ascii=False))
                if action == "purge":
                    print("未加 --yes，未刪除", file=sys.stderr)
                return 0
            result = purge(session, cfg.storage_root, actor="cli")
        print(json.dumps(result, ensure_ascii=False))
        return 0
    except Exception as exc:
        logging.getLogger("radio.test_data").exception("test-data failed")
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


def transcribe_sample(path: str) -> int:
    """本機轉錄單一檔案並輸出原始 segments（不碰 DB）。"""
    from dataclasses import asdict

    from worker.config import transcribe_target_from_env
    from worker.transcribe.engine import build_engine

    model, download_root = transcribe_target_from_env()
    engine = build_engine(os.environ.get("TRANSCRIBE_ENGINE", "faster_whisper"),
                          model, download_root=download_root)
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
