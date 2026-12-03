#!/usr/bin/env bash
# radio-timeline 安裝／更新（可重跑）。
#
# 兩種用法：
# 1. 發行包：解開後執行
#      sudo bash radio-timeline-0.9.0/deploy/install.sh --mode test
#    程式會放到 /opt/radio-timeline/releases/{VERSION}，current 指向它。
# 2. 既有機器或 git archive：在來源目錄直接執行
#      cd /opt/radio-timeline && sudo bash deploy/install.sh --mode test
#    扁平目錄會改成 releases/+current。資料庫、STORAGE_ROOT、環境檔裡已有的密碼與 htpasswd 不覆寫。
#    place_release 之後一律用 releases/{VERSION}/deploy。沒有 .git 的舊檔要等 health 通過才刪。
#    失敗時 current 還原，舊目錄留著，服務仍用舊版。
#
# --mode test|prod：只在 RADIO_MODE 還沒有值時寫入。test 才執行 seed_demo.py。
# 沒有帶 --mode 時，新環境的 RADIO_MODE 是 test（與舊版一律種示範資料相同）。
# TLS_MODE：none、selfsigned、custom。letsencrypt 尚未支援。
# radio-backup.timer 每日 04:00（Asia/Taipei）備份，保留 BACKUP_KEEP 份。
# 正式模式在切換 current 之前拒絕弱密碼與 0.0.0.0/0、::/0。test 模式只警告。
set -euo pipefail

if [[ -z "${RADIO_INSTALL_REEXEC:-}" ]]; then
  deploy_dir=$(cd "$(dirname "$0")" && pwd)
  source_dir=${RADIO_INSTALL_SOURCE:-$(cd "$deploy_dir/.." && pwd)}
  tmp=$(mktemp /tmp/radio-install.XXXXXX.sh)
  cp "$0" "$tmp"
  chmod 700 "$tmp"
  export RADIO_INSTALL_REEXEC=1
  export RADIO_INSTALL_DEPLOY=$deploy_dir
  export RADIO_INSTALL_SOURCE=$source_dir
  exec bash "$tmp" "$@"
fi

SOURCE=$RADIO_INSTALL_SOURCE
DEPLOY=$RADIO_INSTALL_DEPLOY
MODE_ARG=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --mode)
      MODE_ARG=${2:-}
      shift 2
      ;;
    --mode=*)
      MODE_ARG=${1#*=}
      shift
      ;;
    *)
      echo "未知參數：$1" >&2
      exit 2
      ;;
  esac
done
if [[ -n "$MODE_ARG" && "$MODE_ARG" != "test" && "$MODE_ARG" != "prod" ]]; then
  echo "--mode 只能是 test 或 prod" >&2
  exit 2
fi

if [[ "${RADIO_INSTALL_MODEL_ONLY:-}" == "1" || "${RADIO_INSTALL_PLACE_ONLY:-}" == "1" ]]; then
  APP_ROOT=${RADIO_APP_ROOT:-/opt/radio-timeline}
else
  APP_ROOT=/opt/radio-timeline
fi
ENVF=${RADIO_ENV_FILE:-/etc/radio-timeline/env}
PY=${RADIO_PYTHON:-python3}

run_model() {
  local tree=$1 python=$2 model_dir=$3 model_name=$4 configured=$5
  local download=${RADIO_MODEL_DOWNLOAD:-auto}
  if ! "$python" "$DEPLOY/model_setup.py" prepare \
      --source "$tree" \
      --model-dir "$model_dir" \
      --model "$model_name" \
      --configured-path "$configured" \
      --download "$download"; then
    echo "安裝未完成。" >&2
    exit 4
  fi
}

if [[ "${RADIO_INSTALL_MODEL_ONLY:-}" == "1" ]]; then
  run_model "$SOURCE" "$PY" \
    "${MODEL_DIR:-/var/lib/radio-timeline/models}" \
    "${TRANSCRIBE_MODEL:-small}" \
    "${TRANSCRIBE_MODEL_PATH:-}"
  exit 0
fi

place_release() {
  local version src rel
  version=$(tr -d '[:space:]' < "$SOURCE/VERSION")
  if [[ -z "$version" ]]; then
    echo "找不到 VERSION" >&2
    exit 1
  fi
  src=$(cd "$SOURCE" && pwd -P)
  rel=$APP_ROOT/releases/$version
  mkdir -p "$APP_ROOT/releases"
  FLAT_CLEANUP=0
  if [[ "$src" != "$rel" ]]; then
    rm -rf "$rel"
    mkdir -p "$rel"
    tar -C "$src" \
      --exclude='releases' \
      --exclude='current' \
      --exclude='.git' \
      --exclude='.venv' \
      --exclude='node_modules' \
      --exclude='__pycache__' \
      --exclude='.pytest_cache' \
      --exclude='.ruff_cache' \
      --exclude='dist' \
      -cf - . | tar -C "$rel" -xf -
    if [[ ! -f "$rel/VERSION" || ! -f "$rel/deploy/install.sh" ]]; then
      echo "釋出目錄不完整：$rel" >&2
      exit 1
    fi
  fi
  # 沒有 .git 的扁平目錄等 health 通過才刪。有 .git 的 clone 保留工作樹。
  if [[ ! -d "$APP_ROOT/.git" ]]; then
    local app_phys
    app_phys=$(cd "$APP_ROOT" && pwd -P)
    if [[ "$src" == "$app_phys" ]]; then
      FLAT_CLEANUP=1
    elif [[ "$src" == "$rel" && -e "$APP_ROOT/deploy" && "$APP_ROOT/deploy" != "$rel/deploy" ]]; then
      FLAT_CLEANUP=1
    fi
  fi
  RELEASE=$rel
}

# place_release 只複製。之後的步驟改走新目錄，不再用扁平路徑。
bind_release_paths() {
  SOURCE=$RELEASE
  DEPLOY=$RELEASE/deploy
  export RADIO_INSTALL_SOURCE=$SOURCE
  export RADIO_INSTALL_DEPLOY=$DEPLOY
  if [[ ! -f "$DEPLOY/install.sh" ]]; then
    echo "安裝未完成：找不到 $DEPLOY/install.sh。尚未切換 current，舊目錄仍在。" >&2
    exit 1
  fi
}

switch_current() {
  if [[ -e "$APP_ROOT/current" && ! -L "$APP_ROOT/current" ]]; then
    echo "current 已存在而且不是符號連結，沒有覆蓋。尚未切換服務。" >&2
    exit 1
  fi
  if [[ -L "$APP_ROOT/current" ]]; then
    PREV_CURRENT=$(readlink "$APP_ROOT/current")
  else
    PREV_CURRENT=""
  fi
  ln -sfn "$RELEASE" "$APP_ROOT/current"
  CURRENT_SWITCHED=1
}

restore_previous() {
  trap - ERR
  [[ "${RESTORE_DONE:-}" == "1" ]] && return 0
  RESTORE_DONE=1
  local switched=${CURRENT_SWITCHED:-0}
  if [[ "$switched" == "1" ]]; then
    if [[ -n "${PREV_CURRENT:-}" ]]; then
      ln -sfn "$PREV_CURRENT" "$APP_ROOT/current"
    else
      rm -f "$APP_ROOT/current"
    fi
    CURRENT_SWITCHED=0
  fi
  if [[ "${UNITS_INSTALLED:-}" == "1" ]]; then
    if [[ "${HAD_UNITS:-}" == "1" ]]; then
      cp -a "$UNIT_BACKUP"/* /etc/systemd/system/
      for unit in radio-backup.service radio-backup.timer; do
        if [[ ! -e "$UNIT_BACKUP/$unit" ]]; then
          rm -f "/etc/systemd/system/$unit"
        fi
      done
    else
      rm -f /etc/systemd/system/radio-api.service \
        /etc/systemd/system/radio-worker.service \
        /etc/systemd/system/radio-web.service \
        /etc/systemd/system/radio-backup.service \
        /etc/systemd/system/radio-backup.timer
    fi
    systemctl daemon-reload || true
    if [[ "${SERVICES_RESTARTED:-}" == "1" && "${HAD_UNITS:-}" == "1" ]]; then
      systemctl restart radio-api radio-worker radio-web || true
    fi
    UNITS_INSTALLED=0
  fi
  if [[ "$switched" == "1" ]]; then
    echo "安裝未完成。current 已還原，服務仍用舊版。扁平目錄未刪除。" >&2
  elif [[ -n "${RELEASE:-}" ]]; then
    echo "安裝未完成。尚未切換 current，舊目錄仍在。" >&2
  fi
}

remove_flat_tree() {
  [[ "${FLAT_CLEANUP:-}" == "1" ]] || return 0
  find "$APP_ROOT" -mindepth 1 -maxdepth 1 \
    ! -name releases ! -name current -exec rm -rf {} +
  FLAT_CLEANUP=0
  echo "舊的扁平目錄已移除，服務使用 $APP_ROOT/current。"
}

if [[ "$(id -u)" -ne 0 && "${RADIO_INSTALL_PLACE_ONLY:-}" != "1" \
    && "${RADIO_INSTALL_SECURITY_ONLY:-}" != "1" ]]; then
  echo "請用 root 執行 install.sh" >&2
  exit 1
fi

security_gate() {
  local ht=()
  local mode_args=()
  if [[ -n "${RADIO_HTPASSWD_FILE:-}" && -f "$RADIO_HTPASSWD_FILE" ]]; then
    ht=(--htpasswd "$RADIO_HTPASSWD_FILE")
  fi
  if [[ -n "$MODE_ARG" ]]; then
    mode_args=(--mode "$MODE_ARG")
  fi
  "$PY" "$DEPLOY/security_check.py" --env-file "$ENVF" "${mode_args[@]}" "${ht[@]}"
}

if [[ "${RADIO_INSTALL_PLACE_ONLY:-}" != "1" && -f "$ENVF" ]]; then
  security_gate
  SECURITY_CHECKED=1
elif [[ "${RADIO_INSTALL_SECURITY_ONLY:-}" == "1" ]]; then
  echo "找不到環境檔，無法做安全檢查。" >&2
  exit 1
fi
if [[ "${RADIO_INSTALL_SECURITY_ONLY:-}" == "1" ]]; then
  exit 0
fi

place_release
bind_release_paths
if [[ "${RADIO_INSTALL_PLACE_ONLY:-}" == "1" ]]; then
  echo "deploy=$DEPLOY"
  echo "source=$SOURCE"
  echo "current_switched=${CURRENT_SWITCHED:-0}"
  echo "flat_cleanup=${FLAT_CLEANUP:-0}"
  if [[ -f "$DEPLOY/model_setup.py" ]]; then
    "$PY" "$DEPLOY/model_setup.py" upsert-env --file "$ENVF" \
      --set "RADIO_MODE=${MODE_ARG:-test}"
    echo "followed_deploy=1"
  fi
  exit 0
fi

trap 'code=$?; if [[ "${INSTALL_FINISHED:-}" == "1" ]]; then exit "$code"; fi; restore_previous; exit "$code"' ERR

export DEBIAN_FRONTEND=noninteractive
apt-get install -y -q postgresql nginx apache2-utils openssl python3-venv git ffmpeg curl nodejs npm >/dev/null

id radio >/dev/null 2>&1 || useradd --system --home /var/lib/radio-timeline --shell /usr/sbin/nologin radio
install -d -o radio -g radio -m 755 \
  /audio /var/lib/radio-timeline /var/lib/radio-timeline/audio \
  /var/lib/radio-timeline/hf /var/lib/radio-timeline/models
# CER 樣本不在 STORAGE_ROOT，目錄 750，不給網頁程序讀。
install -d -o radio -g radio -m 750 /var/lib/radio-timeline/eval
install -d -m 755 /etc/radio-timeline

if [[ ! -f "$ENVF" ]]; then
  pw=$(python3 -c 'import secrets;print(secrets.token_urlsafe(24))')
  umask 077
  cat > "$ENVF" <<EOF
DATABASE_URL=postgresql+psycopg://radio:${pw}@127.0.0.1:5432/radio_timeline
IMPORT_ROOTS=/audio
IMPORT_ALLOWED_BASES=/audio
STORAGE_ROOT=/var/lib/radio-timeline/audio
EVAL_ROOT=/var/lib/radio-timeline/eval
TRANSCRIBE_ENGINE=faster_whisper
TRANSCRIBE_MODEL=small
TRANSCRIBE_MODEL_PATH=
TRANSCRIBE_CONCURRENCY=1
MODEL_DIR=/var/lib/radio-timeline/models
HF_HOME=/var/lib/radio-timeline/hf
RADIO_MODE=${MODE_ARG:-test}
TLS_MODE=none
TLS_CERT_PATH=/etc/radio-timeline/tls/radio-timeline.crt
TLS_KEY_PATH=/etc/radio-timeline/tls/radio-timeline.key
TLS_DOMAIN=radio-timeline
BACKUP_ROOT=/var/backups/radio-timeline
BACKUP_KEEP=14
ALERT_CHANNELS=log
ALERT_TELEGRAM_BOT_TOKEN=
ALERT_TELEGRAM_CHAT_ID=
ALERT_SMTP_HOST=
ALERT_SMTP_PORT=587
ALERT_SMTP_USER=
ALERT_SMTP_PASSWORD=
ALERT_EMAIL_TO=
ALERT_WEBHOOK_URL=
ALERT_REPEAT_MINUTES=60
STALE_IMPORT_MINUTES=120
BACKLOG_ALERT_MINUTES=60
TZ=Asia/Taipei
EOF
  unset pw
fi
chmod 600 "$ENVF"
chown root:root "$ENVF"
"$PY" "$DEPLOY/model_setup.py" upsert-env --file "$ENVF" \
  --set "IMPORT_ALLOWED_BASES=/audio" \
  --set "EVAL_ROOT=/var/lib/radio-timeline/eval" \
  --set "RADIO_MODE=${MODE_ARG:-test}" \
  --set "MODEL_DIR=/var/lib/radio-timeline/models" \
  --set "TRANSCRIBE_MODEL_PATH=" \
  --set "TRANSCRIBE_CONCURRENCY=1" \
  --set "TRANSCRIBE_MODEL=small" \
  --set "TRANSCRIBE_ENGINE=faster_whisper" \
  --set "HF_HOME=/var/lib/radio-timeline/hf" \
  --set "TLS_MODE=none" \
  --set "TLS_CERT_PATH=/etc/radio-timeline/tls/radio-timeline.crt" \
  --set "TLS_KEY_PATH=/etc/radio-timeline/tls/radio-timeline.key" \
  --set "TLS_DOMAIN=radio-timeline" \
  --set "BACKUP_ROOT=/var/backups/radio-timeline" \
  --set "BACKUP_KEEP=14" \
  --set "ALERT_CHANNELS=log" \
  --set "ALERT_TELEGRAM_BOT_TOKEN=" \
  --set "ALERT_TELEGRAM_CHAT_ID=" \
  --set "ALERT_SMTP_HOST=" \
  --set "ALERT_SMTP_PORT=587" \
  --set "ALERT_SMTP_USER=" \
  --set "ALERT_SMTP_PASSWORD=" \
  --set "ALERT_EMAIL_TO=" \
  --set "ALERT_WEBHOOK_URL=" \
  --set "ALERT_REPEAT_MINUTES=60" \
  --set "STALE_IMPORT_MINUTES=120" \
  --set "BACKLOG_ALERT_MINUTES=60"

EFFECTIVE=$(sed -n 's/^RADIO_MODE=//p' "$ENVF" | head -n 1)
if [[ "$EFFECTIVE" != "test" && "$EFFECTIVE" != "prod" ]]; then
  echo "RADIO_MODE 必須是 test 或 prod，目前是 ${EFFECTIVE}" >&2
  exit 1
fi
if [[ -n "$MODE_ARG" && "$MODE_ARG" != "$EFFECTIVE" ]]; then
  echo "--mode ${MODE_ARG} 與環境檔 RADIO_MODE=${EFFECTIVE} 不同，已停止。" >&2
  echo "請修改環境檔的 RADIO_MODE，或不帶 --mode 以沿用環境檔。不會自動覆寫 RADIO_MODE。" >&2
  exit 1
fi

dbpw=$(sed -n 's#^DATABASE_URL=postgresql+psycopg://radio:\([^@]*\)@.*#\1#p' "$ENVF" | head -n 1)
systemctl enable --now postgresql
if ! runuser -u postgres -- psql -tAc "select 1 from pg_roles where rolname='radio'" | grep -q 1; then
  runuser -u postgres -- psql -q -v ON_ERROR_STOP=1 -v pw="$dbpw" <<'SQL'
CREATE ROLE radio LOGIN PASSWORD :'pw';
SQL
fi
runuser -u postgres -- psql -tAc "select 1 from pg_database where datname='radio_timeline'" | grep -q 1 \
  || runuser -u postgres -- createdb -O radio radio_timeline
unset dbpw

# 步驟 6 已在切換 current 之前做完。這裡開始建 venv 與資料。
cd "$RELEASE"
chown -R root:root "$RELEASE"
chmod -R a+rX,go-w "$RELEASE"
if [[ ! -x "$RELEASE/.venv/bin/python" ]]; then
  python3 -m venv "$RELEASE/.venv"
fi
"$RELEASE/.venv/bin/pip" install -q --upgrade pip uv
UV_PROJECT_ENVIRONMENT="$RELEASE/.venv" "$RELEASE/.venv/bin/uv" sync --frozen --no-dev --extra worker -q

model_dir=$(sed -n 's/^MODEL_DIR=//p' "$ENVF" | head -n 1)
model_name=$(sed -n 's/^TRANSCRIBE_MODEL=//p' "$ENVF" | head -n 1)
configured=$(sed -n 's/^TRANSCRIBE_MODEL_PATH=//p' "$ENVF" | head -n 1)
set +e
resolved=$(run_model "$RELEASE" "$RELEASE/.venv/bin/python" \
  "${model_dir:-/var/lib/radio-timeline/models}" \
  "${model_name:-small}" \
  "$configured")
model_code=$?
set -e
if [[ "$model_code" -ne 0 ]]; then
  echo "安裝未完成。尚未切換 current，舊目錄仍在。" >&2
  exit 4
fi
if [[ -z "$configured" && -n "$resolved" ]]; then
  "$PY" "$DEPLOY/model_setup.py" write-if-blank \
    --file "$ENVF" --key TRANSCRIBE_MODEL_PATH --value "$resolved"
fi
if [[ -n "${model_dir:-}" ]]; then
  chown -R radio:radio "$model_dir"
fi

set -a
# shellcheck disable=SC1090
. "$ENVF"
set +a
unset ADMIN_PASSWORD
"$RELEASE/.venv/bin/alembic" upgrade head
"$RELEASE/.venv/bin/python" "$DEPLOY/seed_channel.py"
if [[ "$EFFECTIVE" == "test" ]]; then
  "$RELEASE/.venv/bin/python" "$DEPLOY/seed_demo.py"
else
  echo "RADIO_MODE=prod，略過 seed_demo.py"
fi

marker=$RELEASE/web/.next/radio-release
ver=$(tr -d '[:space:]' < "$RELEASE/VERSION")
if [[ -f "$marker" && "$(tr -d '[:space:]' < "$marker")" == "$ver" ]]; then
  if [[ ! -x "$RELEASE/web/node_modules/.bin/next" ]]; then
    (cd "$RELEASE/web" && npm ci --omit=dev --no-audit --no-fund)
  fi
else
  (cd "$RELEASE/web" && npm ci --no-audit --no-fund && API_ORIGIN=http://127.0.0.1:8000 npm run build)
fi
chown -R radio:radio "$RELEASE/web/.next"
chmod -R a+rX,go-w "$RELEASE"

if [[ "${SECURITY_CHECKED:-}" != "1" ]]; then
  security_gate
fi
tls=$(sed -n 's/^TLS_MODE=//p' "$ENVF" | head -n 1)
tls=${tls:-none}
cert=$(sed -n 's/^TLS_CERT_PATH=//p' "$ENVF" | head -n 1)
key=$(sed -n 's/^TLS_KEY_PATH=//p' "$ENVF" | head -n 1)
domain=$(sed -n 's/^TLS_DOMAIN=//p' "$ENVF" | head -n 1)
site=$(mktemp)
if [[ "$tls" == "none" ]]; then
  "$PY" "$DEPLOY/nginx/render_site.py" render --tls-mode none --output "$site"
elif [[ "$tls" == "selfsigned" ]]; then
  "$PY" "$DEPLOY/nginx/render_site.py" ensure-selfsigned \
    --cert "$cert" --key "$key" --domain "${domain:-radio-timeline}"
  "$PY" "$DEPLOY/nginx/render_site.py" render --tls-mode selfsigned \
    --cert "$cert" --key "$key" --output "$site"
elif [[ "$tls" == "custom" ]]; then
  "$PY" "$DEPLOY/nginx/render_site.py" render --tls-mode custom \
    --cert "$cert" --key "$key" --output "$site"
else
  echo "TLS_MODE=${tls} 無法安裝。尚未切換 current，舊目錄仍在。" >&2
  exit 1
fi
switch_current
UNIT_BACKUP=$(mktemp -d)
HAD_UNITS=0
for unit in radio-api.service radio-worker.service radio-web.service \
    radio-backup.service radio-backup.timer; do
  if [[ -f "/etc/systemd/system/${unit}" ]]; then
    cp -a "/etc/systemd/system/${unit}" "$UNIT_BACKUP/"
    HAD_UNITS=1
  fi
done
install -m 644 \
  "$DEPLOY/systemd/radio-api.service" \
  "$DEPLOY/systemd/radio-worker.service" \
  "$DEPLOY/systemd/radio-web.service" \
  "$DEPLOY/systemd/radio-backup.service" \
  "$DEPLOY/systemd/radio-backup.timer" \
  /etc/systemd/system/
UNITS_INSTALLED=1
permit=()
if [[ "$EFFECTIVE" == "test" ]]; then
  permit=(--permit-default-route)
fi
"$PY" "$DEPLOY/nginx/admin_access.py" provision \
  --env-file "$ENVF" \
  --htpasswd /etc/nginx/radio-timeline.htpasswd \
  --allow-file /etc/nginx/snippets/radio-timeline-admin-allow.conf \
  "${permit[@]}"
install -m 644 "$DEPLOY/nginx/admin-auth.conf" /etc/nginx/snippets/radio-timeline-admin-auth.conf
install -m 644 "$site" /etc/nginx/sites-available/radio-timeline.conf
rm -f "$site"
ln -sf /etc/nginx/sites-available/radio-timeline.conf /etc/nginx/sites-enabled/radio-timeline.conf
rm -f /etc/nginx/sites-enabled/default
nginx -t
systemctl daemon-reload
systemctl enable radio-api radio-worker radio-web nginx
SERVICES_RESTARTED=1
systemctl restart radio-api radio-worker radio-web
systemctl reload nginx || systemctl restart nginx

ok=0
for _ in $(seq 1 60); do
  if curl -sf -o /dev/null http://127.0.0.1/api/health \
      || curl -sf -o /dev/null http://127.0.0.1:8000/api/health; then
    ok=1
    break
  fi
  sleep 1
done
if [[ "$ok" -ne 1 ]]; then
  echo "/api/health 在 60 秒內沒有回 200。" >&2
  restore_previous
  exit 1
fi

INSTALL_FINISHED=1
remove_flat_tree

if ! bash "$DEPLOY/selftest_stt.sh"; then
  echo "安裝未完成：語音轉文字自檢沒有通過。current 已指向新版，扁平目錄的處理已結束。" >&2
  exit 4
fi

systemctl enable --now radio-backup.timer
echo "已啟用 radio-backup.timer（每日 04:00 Asia/Taipei，保留 BACKUP_KEEP 份）。"
echo "install done: version $(tr -d '[:space:]' < "$RELEASE/VERSION") mode ${EFFECTIVE}"
