#!/usr/bin/env bash
# 用發行包升級。先備份，失敗則退回上一版。
#   sudo bash deploy/upgrade.sh radio-timeline-0.9.0.tar.gz
# 安全檢查以環境檔 RADIO_MODE 為準，不帶 --mode。不覆寫已有環境鍵，不印密鑰。
set -euo pipefail
umask 077
if [[ $# -ne 1 ]]; then
  echo "用法：deploy/upgrade.sh {tarball}" >&2
  exit 2
fi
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
export RADIO_PYTHON="$PY"
exec "$PY" "$ROOT/deploy/upgrade_run.py" "$1"
