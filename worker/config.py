"""Worker 設定（鍵名依 Spec 11.1，讀環境變數 / /etc/radio-timeline/env）。"""

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class WorkerSettings:
    database_url: str
    import_roots: list[str]
    storage_root: str
    import_interval_minutes: int = 5
    transcribe_engine: str = "faster_whisper"
    transcribe_model: str = "small"
    transcribe_model_path: str = ""
    model_dir: str = ""
    transcribe_concurrency: int = 1
    transcribe_poll_seconds: int = 10

    def engine_target(self) -> tuple[str, str | None]:
        """有 TRANSCRIBE_MODEL_PATH 時用該目錄，否則用模型名稱與 MODEL_DIR。"""
        return transcribe_target_from_env(
            self.transcribe_model_path, self.transcribe_model, self.model_dir,
        )

    @classmethod
    def from_env(cls) -> "WorkerSettings":
        return cls(
            database_url=os.environ["DATABASE_URL"],
            import_roots=[r.strip() for r in os.environ.get("IMPORT_ROOTS", "/audio").split(",")
                          if r.strip()],
            storage_root=os.environ.get("STORAGE_ROOT", "/var/lib/radio-timeline/audio"),
            transcribe_engine=os.environ.get("TRANSCRIBE_ENGINE", "faster_whisper"),
            transcribe_model=os.environ.get("TRANSCRIBE_MODEL", "small"),
            transcribe_model_path=os.environ.get("TRANSCRIBE_MODEL_PATH", ""),
            model_dir=os.environ.get("MODEL_DIR", ""),
            transcribe_concurrency=int(os.environ.get("TRANSCRIBE_CONCURRENCY", "1")),
        )


def transcribe_target_from_env(
    model_path: str | None = None,
    model_name: str | None = None,
    model_dir: str | None = None,
) -> tuple[str, str | None]:
    """TRANSCRIBE_MODEL_PATH 非空時優先，且不再用 download_root。"""
    path = (model_path if model_path is not None else os.environ.get("TRANSCRIBE_MODEL_PATH", ""))
    path = path.strip()
    if path:
        return path, None
    name = model_name if model_name is not None else os.environ.get("TRANSCRIBE_MODEL", "small")
    name = name.strip() or "small"
    root = model_dir if model_dir is not None else os.environ.get("MODEL_DIR", "")
    root = root.strip()
    return name, root or None
