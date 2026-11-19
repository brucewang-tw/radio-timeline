#!/usr/bin/env bash
# 用目前設定轉錄 deploy/stt-selftest.mp3。
# 音檔是 espeak-ng -v cmn 合成的短句「無線電時間軸語音測試」，不是真實通聯。
# 轉錄文字非空，而且耗時 < 120 秒，才算通過。失敗結束碼 4。
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
MP3="$ROOT/deploy/stt-selftest.mp3"
ENVF=${RADIO_ENV_FILE:-/etc/radio-timeline/env}
if [[ -f "$ENVF" ]]; then
  set -a
  # shellcheck disable=SC1090
  . "$ENVF"
  set +a
  unset ADMIN_PASSWORD
fi
if [[ ! -f "$MP3" ]]; then
  echo "語音轉文字自檢失敗：找不到 $MP3" >&2
  exit 4
fi
PY=${RADIO_PYTHON:-}
if [[ -z "$PY" ]]; then
  if [[ -x "$ROOT/.venv/bin/python" ]]; then
    PY="$ROOT/.venv/bin/python"
  else
    PY=python3
  fi
fi
cd "$ROOT"
set +e
"$PY" - "$MP3" <<'PY'
import os
import sys
import time
from pathlib import Path

mp3 = sys.argv[1]
root = Path.cwd()
sys.path.insert(0, str(root))
from worker.config import transcribe_target_from_env
from worker.transcribe.engine import build_engine

model, download_root = transcribe_target_from_env()
engine_name = os.environ.get("TRANSCRIBE_ENGINE", "faster_whisper")
started = time.monotonic()
try:
    raw = build_engine(engine_name, model, download_root=download_root).transcribe(mp3)
except Exception as exc:
    print(f"語音轉文字自檢失敗：{exc}", file=sys.stderr)
    sys.exit(4)
elapsed = time.monotonic() - started
text = "".join(segment.text for segment in raw.segments).strip()
print(text)
print(f"elapsed={elapsed:.2f}", file=sys.stderr)
if not text:
    print("語音轉文字自檢失敗：轉錄結果是空的", file=sys.stderr)
    sys.exit(4)
if elapsed >= 120:
    print(f"語音轉文字自檢失敗：耗時 {elapsed:.1f} 秒，超過 120 秒", file=sys.stderr)
    sys.exit(4)
PY
code=$?
set -e
if [[ "$code" -ne 0 ]]; then
  exit 4
fi
echo "語音轉文字自檢通過"
exit 0
