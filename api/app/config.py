"""API 設定（鍵名依 Spec 11.1，讀環境變數）。"""

import os


def database_url() -> str:
    return os.environ["DATABASE_URL"]


def storage_root() -> str:
    return os.environ.get("STORAGE_ROOT", "/var/lib/radio-timeline/audio")
