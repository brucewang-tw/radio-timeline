"""python -m worker eval-cer。只讀樣本集，不寫資料庫，也不把樣本送進 API。"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from worker.eval.cer import cer_ratio, score_pair
from worker.eval.paths import eval_root, roots_overlap, storage_root
from worker.transcribe.bench import BenchUsage, resolve_target
from worker.transcribe.engine import RawTranscript, build_engine

OFFICIAL_MINIMUM = 30


class EvalUsage(Exception):
    """參數或樣本集不對。結束碼 2。"""


def model_label(model: str | None) -> str:
    if model and model.strip():
        return model.strip()
    return os.environ.get("TRANSCRIBE_MODEL", "small").strip() or "small"


def load_manifest(root: Path) -> list[dict[str, str]]:
    path = root / "manifest.jsonl"
    if not root.is_dir():
        raise EvalUsage(f"樣本集目錄不存在：{root}")
    if not path.is_file():
        raise EvalUsage(f"找不到 {path}")
    rows: list[dict[str, str]] = []
    seen: set[str] = set()
    for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError as exc:
            raise EvalUsage(f"manifest.jsonl 第 {lineno} 行不是 JSON") from exc
        rel = obj.get("file") if isinstance(obj, dict) else None
        reference = obj.get("reference") if isinstance(obj, dict) else None
        if not isinstance(rel, str) or rel == "" or not isinstance(reference, str):
            raise EvalUsage(f"manifest.jsonl 第 {lineno} 行需要 file 與 reference 字串")
        if rel in seen:
            raise EvalUsage(f"manifest.jsonl 重複檔案：{rel}")
        seen.add(rel)
        rows.append({"file": rel, "reference": reference})
    if not rows:
        raise EvalUsage("manifest.jsonl 沒有樣本")
    return rows


def resolve_sample(root: Path, rel: str) -> Path:
    rel_path = Path(rel)
    if rel_path.is_absolute() or ".." in rel_path.parts:
        raise EvalUsage(f"樣本路徑必須是 EVAL_ROOT 內的相對路徑：{rel}")
    root_resolved = root.resolve()
    path = (root_resolved / rel_path).resolve()
    if path == root_resolved or root_resolved not in path.parents:
        raise EvalUsage(f"樣本路徑超出 EVAL_ROOT：{rel}")
    if not path.is_file():
        raise EvalUsage(f"找不到樣本：{rel}")
    return path


def hypothesis_text(raw: RawTranscript) -> str:
    return "\n".join(segment.text for segment in raw.segments)


def evaluate(root: Path, rows: list[dict[str, str]], engine, model: str) -> dict:
    items = []
    for row in rows:
        path = resolve_sample(root, row["file"])
        raw = engine.transcribe(str(path))
        hypothesis = hypothesis_text(raw)
        scored = score_pair(row["reference"], hypothesis)
        items.append({
            "file": row["file"],
            "reference": row["reference"],
            "hypothesis": hypothesis,
            "normalized_reference": scored.normalized_reference,
            "normalized_hypothesis": scored.normalized_hypothesis,
            "distance": scored.distance,
            "ref_chars": scored.ref_chars,
            "cer": scored.cer,
        })
    distance = sum(item["distance"] for item in items)
    ref_chars = sum(item["ref_chars"] for item in items)
    engine_name = getattr(engine, "name", None) or model
    return {
        "model": model,
        "engine": engine_name,
        "eval_root": str(root),
        "count": len(items),
        "official_minimum": OFFICIAL_MINIMUM,
        "distance": distance,
        "ref_chars": ref_chars,
        "cer": cer_ratio(distance, ref_chars),
        "items": items,
    }


def format_cer(value: float | None) -> str:
    if value is None:
        return "null"
    return f"{value:.4f}"


def format_report(report: dict) -> str:
    lines = [
        f"{item['file']} distance={item['distance']} ref_chars={item['ref_chars']} "
        f"cer={format_cer(item['cer'])}"
        for item in report["items"]
    ]
    lines.append(
        f"overall distance={report['distance']} ref_chars={report['ref_chars']} "
        f"cer={format_cer(report['cer'])} count={report['count']} model={report['model']}"
    )
    return "\n".join(lines)


def eval_cer_command(model: str | None, sample_set: str | None, json_path: str | None) -> int:
    try:
        root = Path(sample_set) if sample_set else eval_root()
        if roots_overlap(root, storage_root()):
            raise EvalUsage("EVAL_ROOT 不可與 STORAGE_ROOT 重疊")
        rows = load_manifest(root)
        label = model_label(model)
        target, download = resolve_target(model)
        engine_name = os.environ.get("TRANSCRIBE_ENGINE", "faster_whisper")
        engine = build_engine(engine_name, target, download_root=download)
        report = evaluate(root, rows, engine, label)
    except (EvalUsage, BenchUsage) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except Exception as exc:
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    print(format_report(report))
    if report["count"] < OFFICIAL_MINIMUM:
        print(
            f"正式樣本以 {OFFICIAL_MINIMUM} 段起步，目前 {report['count']} 段",
            file=sys.stderr,
        )
    if json_path:
        try:
            Path(json_path).write_text(
                json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
        except OSError as exc:
            print(f"無法寫入結果：{exc}", file=sys.stderr)
            return 1
    return 0
