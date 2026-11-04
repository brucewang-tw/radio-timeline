"""測試用：以 ffmpeg 產生真實 MP3（不同頻率 → 不同內容 hash）。"""
import os
import shutil
import subprocess

import pytest

FFMPEG = os.environ.get("FFMPEG_PATH") or shutil.which("ffmpeg")


def make_mp3(path, freq=1000, seconds=2):
    if not FFMPEG:
        pytest.skip("ffmpeg not available")
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([FFMPEG, "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                    f"sine=frequency={freq}:duration={seconds}", "-ac", "1", "-b:a", "32k",
                    str(path)], check=True)
    return path
