"""EVAL_ROOT 與 STORAGE_ROOT 的邊界。

樣本集預設在 /var/lib/radio-timeline/eval，不在音訊儲存區底下。
兩邊路徑重疊時，eval-cer 拒絕執行，音訊 API 也不送出落在樣本集裡的檔案。
"""

from __future__ import annotations

import os
from pathlib import Path

DEFAULT_EVAL_ROOT = "/var/lib/radio-timeline/eval"
DEFAULT_STORAGE_ROOT = "/var/lib/radio-timeline/audio"


def eval_root() -> Path:
    raw = os.environ.get("EVAL_ROOT", "").strip()
    return Path(raw or DEFAULT_EVAL_ROOT)


def storage_root() -> Path:
    raw = os.environ.get("STORAGE_ROOT", "").strip()
    return Path(raw or DEFAULT_STORAGE_ROOT)


def is_within(path: Path, parent: Path) -> bool:
    """path 等於 parent，或在 parent 裡面。不要求路徑已存在。"""
    path = path.resolve()
    parent = parent.resolve()
    return path == parent or parent in path.parents


def roots_overlap(eval_path: Path, storage_path: Path) -> bool:
    return is_within(eval_path, storage_path) or is_within(storage_path, eval_path)
