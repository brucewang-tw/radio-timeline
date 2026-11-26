#!/usr/bin/env bash
# 每日備份資料庫、逐字稿與設定。音訊不備份。
# 失敗結束碼非 0，並寫 backup.failed（TK-56 告警掛點，目前只進 stderr／journald）。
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
exec "$PY" "$ROOT/deploy/backup_run.py"
