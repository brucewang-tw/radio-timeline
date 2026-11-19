#!/usr/bin/env bash
# 產出 radio-timeline-{VERSION}.tar.gz。
#   deploy/build_release.sh [--with-model] [--output 目錄]
# --with-model 另產 radio-timeline-{VERSION}-offline.tar.gz，內含 models/faster-whisper-small/。
# 測試可設 RADIO_MODEL_SRC 指向已備好的模型目錄，避免在測試裡下載。
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
WITH_MODEL=0
OUT="$ROOT/dist"
while [[ $# -gt 0 ]]; do
  case "$1" in
    --with-model) WITH_MODEL=1; shift ;;
    --output) OUT=$2; shift 2 ;;
    *) echo "未知參數：$1" >&2; exit 2 ;;
  esac
done
VERSION=$(tr -d '[:space:]' < "$ROOT/VERSION")
if [[ -z "$VERSION" ]]; then
  echo "VERSION 是空的" >&2
  exit 1
fi
if [[ ! -f "$ROOT/web/.next/BUILD_ID" ]]; then
  (cd "$ROOT/web" && npm ci --no-audit --no-fund && API_ORIGIN=http://127.0.0.1:8000 npm run build)
fi
printf '%s\n' "$VERSION" > "$ROOT/web/.next/radio-release"

STAGE=$(mktemp -d)
cleanup() { rm -rf "$STAGE"; }
trap cleanup EXIT
PREFIX="radio-timeline-$VERSION"
DEST="$STAGE/$PREFIX"
mkdir -p "$DEST"
tar -C "$ROOT" \
  --exclude='.git' \
  --exclude='.venv' \
  --exclude='node_modules' \
  --exclude='__pycache__' \
  --exclude='.pytest_cache' \
  --exclude='.ruff_cache' \
  --exclude='dist' \
  --exclude='web/.next/cache' \
  -cf - \
  api worker web migrations deploy \
  pyproject.toml uv.lock alembic.ini README.md VERSION CHANGELOG.md \
  | tar -C "$DEST" -xf -

required=(
  VERSION
  CHANGELOG.md
  uv.lock
  deploy/install.sh
  deploy/build_release.sh
  deploy/selftest_stt.sh
  deploy/stt-selftest.mp3
  web/.next/BUILD_ID
)
for rel in "${required[@]}"; do
  if [[ ! -e "$DEST/$rel" ]]; then
    echo "發行包缺少 $rel" >&2
    exit 1
  fi
done
if [[ -d "$DEST/models" ]]; then
  echo "一般發行包不應含 models/" >&2
  exit 1
fi

mkdir -p "$OUT"
tar -C "$STAGE" -czf "$OUT/radio-timeline-$VERSION.tar.gz" "$PREFIX"
echo "wrote $OUT/radio-timeline-$VERSION.tar.gz"

if [[ "$WITH_MODEL" -eq 1 ]]; then
  MODEL_DEST="$DEST/models/faster-whisper-small"
  mkdir -p "$MODEL_DEST"
  if [[ -n "${RADIO_MODEL_SRC:-}" ]]; then
    cp -a "$RADIO_MODEL_SRC"/. "$MODEL_DEST"/
  else
    PY=$ROOT/.venv/bin/python
    if [[ ! -x "$PY" ]]; then
      PY=python3
    fi
    "$PY" "$ROOT/deploy/model_setup.py" download --model "${TRANSCRIBE_MODEL:-small}" --dest "$MODEL_DEST"
  fi
  if [[ ! -s "$MODEL_DEST/model.bin" ]]; then
    echo "離線模型缺少 model.bin" >&2
    exit 1
  fi
  tar -C "$STAGE" -czf "$OUT/radio-timeline-$VERSION-offline.tar.gz" "$PREFIX"
  echo "wrote $OUT/radio-timeline-$VERSION-offline.tar.gz"
fi
