#!/usr/bin/env bash
# 從備份目錄還原。預設不覆蓋已有資料，也不還原設定檔。
#   deploy/restore.sh --from DIR [--with-config] [--force]
# 校驗失敗或未加 --force 而資料庫已有資料時，不會停服務。
set -euo pipefail
umask 077
ROOT=$(cd "$(dirname "$0")/.." && pwd)
ENV_FILE=${RADIO_ENV_FILE:-/etc/radio-timeline/env}
if [[ -f "$ENV_FILE" ]]; then
  set -a
  # shellcheck disable=SC1090
  . "$ENV_FILE"
  set +a
fi
unset ADMIN_PASSWORD || true
export PYTHONPATH="$ROOT${PYTHONPATH:+:$PYTHONPATH}"
APP_ROOT=${RADIO_APP_ROOT:-/opt/radio-timeline}
PY=${RADIO_PYTHON:-}
if [[ -z "$PY" ]]; then
  if [[ -x "$APP_ROOT/current/.venv/bin/python" ]]; then
    PY=$APP_ROOT/current/.venv/bin/python
  elif [[ -x "$ROOT/.venv/bin/python" ]]; then
    PY=$ROOT/.venv/bin/python
  else
    PY=python3
  fi
fi
exec "$PY" "$ROOT/deploy/restore_run.py" "$@"
