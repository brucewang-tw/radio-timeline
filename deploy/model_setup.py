"""安裝時準備 faster-whisper 模型，以及只補缺的環境檔鍵。

失敗（模型缺失、損壞、下載不到）結束碼 4，訊息含原因。
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

REPOS = {
    "tiny": "Systran/faster-whisper-tiny",
    "base": "Systran/faster-whisper-base",
    "small": "Systran/faster-whisper-small",
    "medium": "Systran/faster-whisper-medium",
    "large-v2": "Systran/faster-whisper-large-v2",
    "large-v3": "Systran/faster-whisper-large-v3",
}
BUNDLED_NAME = "faster-whisper-small"


class ModelSetupError(Exception):
    pass


def has_weights(path: Path) -> bool:
    weight = path / "model.bin"
    try:
        return weight.is_file() and weight.stat().st_size > 0
    except OSError:
        return False


def copy_model(src: Path, dest: Path) -> None:
    if dest.exists():
        shutil.rmtree(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(src, dest)


def download_named(model: str, dest: Path) -> None:
    repo = REPOS.get(model)
    if repo is None:
        raise ModelSetupError(f"不認識的 TRANSCRIBE_MODEL：{model}")
    from huggingface_hub import snapshot_download

    dest.mkdir(parents=True, exist_ok=True)
    snapshot_download(repo_id=repo, local_dir=str(dest))


def prepare_model(
    source: Path,
    model_dir: Path,
    model_name: str,
    configured_path: str,
    download_mode: str,
) -> Path:
    """回傳要用的模型目錄。已設定且可用的路徑不覆蓋。"""
    configured = configured_path.strip()
    if configured:
        path = Path(configured)
        if not has_weights(path):
            raise ModelSetupError(
                f"TRANSCRIBE_MODEL_PATH 指向的模型缺失或損壞：{path} 沒有可用的 model.bin"
            )
        return path
    bundled = source / "models" / BUNDLED_NAME
    dest = model_dir / BUNDLED_NAME
    if bundled.exists():
        if not has_weights(bundled):
            raise ModelSetupError(
                f"發行包內的模型缺失或損壞：{bundled} 沒有可用的 model.bin"
            )
        copy_model(bundled, dest)
        if not has_weights(dest):
            raise ModelSetupError(f"複製後模型缺失或損壞：{dest} 沒有可用的 model.bin")
        return dest
    if download_mode == "fail":
        raise ModelSetupError("沒有離線模型，線上下載失敗")
    if download_mode == "offline":
        raise ModelSetupError("沒有離線模型，而且這次不允許線上下載")
    try:
        download_named(model_name or "small", dest)
    except ModelSetupError:
        raise
    except Exception as exc:
        name = model_name or "small"
        raise ModelSetupError(f"沒有離線模型，線上下載 {name} 失敗：{exc}") from exc
    if not has_weights(dest):
        raise ModelSetupError(f"下載後模型缺失或損壞：{dest} 沒有可用的 model.bin")
    return dest


def _pairs(items: list[str]) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for item in items:
        if "=" not in item:
            raise SystemExit(f"--set 需要 KEY=VALUE：{item}")
        key, value = item.split("=", 1)
        if not key:
            raise SystemExit(f"--set 的鍵是空的：{item}")
        out.append((key, value))
    return out


def upsert_missing(path: Path, updates: list[tuple[str, str]]) -> list[str]:
    """只補還沒有的鍵。已存在的鍵（含空值與密碼）不改。回傳新寫入的鍵。"""
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    present: set[str] = set()
    for line in text.splitlines():
        if not line or line.lstrip().startswith("#") or "=" not in line:
            continue
        present.add(line.split("=", 1)[0])
    added = [(key, value) for key, value in updates if key not in present]
    if not added:
        return []
    body = text
    if body and not body.endswith("\n"):
        body += "\n"
    body += "".join(f"{key}={value}\n" for key, value in added)
    path.write_text(body, encoding="utf-8")
    return [key for key, _value in added]


def write_if_blank(path: Path, key: str, value: str) -> bool:
    """鍵不存在或值是空白時才寫入。已有非空值不覆蓋。"""
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    lines = text.splitlines()
    found = False
    changed = False
    out: list[str] = []
    for line in lines:
        if line.startswith(f"{key}=") and not found:
            found = True
            current = line.split("=", 1)[1]
            if current.strip() == "" and value != "":
                out.append(f"{key}={value}")
                changed = True
            else:
                out.append(line)
        else:
            out.append(line)
    if not found and value != "":
        out.append(f"{key}={value}")
        changed = True
    if changed:
        path.write_text("\n".join(out) + "\n", encoding="utf-8")
    return changed


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="準備語音轉文字模型與環境檔缺鍵")
    sub = parser.add_subparsers(dest="cmd", required=True)

    prep = sub.add_parser("prepare")
    prep.add_argument("--source", type=Path, required=True)
    prep.add_argument("--model-dir", type=Path, required=True)
    prep.add_argument("--model", default="small")
    prep.add_argument("--configured-path", default="")
    prep.add_argument("--download", choices=["auto", "fail", "offline"], default="auto")

    down = sub.add_parser("download")
    down.add_argument("--model", default="small")
    down.add_argument("--dest", type=Path, required=True)

    up = sub.add_parser("upsert-env")
    up.add_argument("--file", type=Path, required=True)
    up.add_argument("--set", action="append", default=[], dest="sets")

    blank = sub.add_parser("write-if-blank")
    blank.add_argument("--file", type=Path, required=True)
    blank.add_argument("--key", required=True)
    blank.add_argument("--value", required=True)

    args = parser.parse_args(argv)
    try:
        if args.cmd == "prepare":
            path = prepare_model(
                args.source, args.model_dir, args.model, args.configured_path, args.download,
            )
            print(path)
            return 0
        if args.cmd == "download":
            download_named(args.model, args.dest)
            if not has_weights(args.dest):
                raise ModelSetupError(f"下載後模型缺失或損壞：{args.dest} 沒有可用的 model.bin")
            print(args.dest)
            return 0
        if args.cmd == "upsert-env":
            upsert_missing(args.file, _pairs(args.sets))
            return 0
        write_if_blank(args.file, args.key, args.value)
        return 0
    except ModelSetupError as exc:
        print(f"模型缺失或損壞：{exc}", file=sys.stderr)
        return 4


if __name__ == "__main__":
    sys.exit(main())
