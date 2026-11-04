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
    transcribe_concurrency: int = 1
    transcribe_poll_seconds: int = 10

    @classmethod
    def from_env(cls) -> "WorkerSettings":
        return cls(
            database_url=os.environ["DATABASE_URL"],
            import_roots=[r.strip() for r in os.environ.get("IMPORT_ROOTS", "/audio").split(",")
                          if r.strip()],
            storage_root=os.environ.get("STORAGE_ROOT", "/var/lib/radio-timeline/audio"),
            transcribe_engine=os.environ.get("TRANSCRIBE_ENGINE", "faster_whisper"),
            transcribe_model=os.environ.get("TRANSCRIBE_MODEL", "small"),
            transcribe_concurrency=int(os.environ.get("TRANSCRIBE_CONCURRENCY", "1")),
        )
