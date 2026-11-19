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
#
# --mode test|prod：只在 RADIO_MODE 還沒有值時寫入。test 才執行 seed_demo.py。
# 沒有帶 --mode 時，新環境的 RADIO_MODE 是 test（與舊版一律種示範資料相同）。
# TLS_MODE 目前只接受 none（HTTPS 是 TK-52）。radio-backup.timer 只預留（TK-53）。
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
    # git archive 的扁平目錄沒有 .git，收進 releases 後清掉舊檔，只留 current。
    # 有 .git 的 clone 保留工作樹，避免拆掉版本庫；服務仍走 current。
    if [[ "$src" == "$(cd "$APP_ROOT" && pwd -P)" && ! -d "$APP_ROOT/.git" ]]; then
      find "$APP_ROOT" -mindepth 1 -maxdepth 1 \
        ! -name releases ! -name current -exec rm -rf {} +
    fi
  fi
  if [[ -e "$APP_ROOT/current" && ! -L "$APP_ROOT/current" ]]; then
    echo "current 已存在而且不是符號連結，沒有覆蓋。" >&2
    exit 1
  fi
  ln -sfn "$rel" "$APP_ROOT/current"
  RELEASE=$rel
}

if [[ "$(id -u)" -ne 0 && "${RADIO_INSTALL_PLACE_ONLY:-}" != "1" ]]; then
  echo "請用 root 執行 install.sh" >&2
  exit 1
fi

place_release
if [[ "${RADIO_INSTALL_PLACE_ONLY:-}" == "1" ]]; then
  echo "current=$(readlink -f "$APP_ROOT/current")"
  exit 0
fi

export DEBIAN_FRONTEND=noninteractive
apt-get install -y -q postgresql nginx apache2-utils openssl python3-venv git ffmpeg curl nodejs npm >/dev/null

id radio >/dev/null 2>&1 || useradd --system --home /var/lib/radio-timeline --shell /usr/sbin/nologin radio
install -d -o radio -g radio -m 755 \
  /audio /var/lib/radio-timeline /var/lib/radio-timeline/audio \
  /var/lib/radio-timeline/hf /var/lib/radio-timeline/models
install -d -m 755 /etc/radio-timeline

if [[ ! -f "$ENVF" ]]; then
  pw=$(python3 -c 'import secrets;print(secrets.token_urlsafe(24))')
  umask 077
  cat > "$ENVF" <<EOF
DATABASE_URL=postgresql+psycopg://radio:${pw}@127.0.0.1:5432/radio_timeline
IMPORT_ROOTS=/audio
IMPORT_ALLOWED_BASES=/audio
STORAGE_ROOT=/var/lib/radio-timeline/audio
TRANSCRIBE_ENGINE=faster_whisper
TRANSCRIBE_MODEL=small
TRANSCRIBE_MODEL_PATH=
TRANSCRIBE_CONCURRENCY=1
MODEL_DIR=/var/lib/radio-timeline/models
HF_HOME=/var/lib/radio-timeline/hf
RADIO_MODE=${MODE_ARG:-test}
TZ=Asia/Taipei
EOF
  unset pw
fi
chmod 600 "$ENVF"
chown root:root "$ENVF"
"$PY" "$DEPLOY/model_setup.py" upsert-env --file "$ENVF" \
  --set "IMPORT_ALLOWED_BASES=/audio" \
  --set "RADIO_MODE=${MODE_ARG:-test}" \
  --set "MODEL_DIR=/var/lib/radio-timeline/models" \
  --set "TRANSCRIBE_MODEL_PATH=" \
  --set "TRANSCRIBE_CONCURRENCY=1" \
  --set "TRANSCRIBE_MODEL=small" \
  --set "TRANSCRIBE_ENGINE=faster_whisper" \
  --set "HF_HOME=/var/lib/radio-timeline/hf"

EFFECTIVE=$(sed -n 's/^RADIO_MODE=//p' "$ENVF" | head -n 1)
if [[ "$EFFECTIVE" != "test" && "$EFFECTIVE" != "prod" ]]; then
  echo "RADIO_MODE 必須是 test 或 prod，目前是 ${EFFECTIVE}" >&2
  exit 1
fi
if [[ -n "$MODE_ARG" && "$MODE_ARG" != "$EFFECTIVE" ]]; then
  echo "RADIO_MODE 已是 ${EFFECTIVE}，不覆寫（這次的 --mode ${MODE_ARG} 沒有寫入）。" >&2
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

# 步驟 6：弱密碼與 CIDR 拒絕留給 TK-52。這裡只保留 RADIO_MODE。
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
"$RELEASE/.venv/bin/python" "$RELEASE/deploy/seed_channel.py"
if [[ "$EFFECTIVE" == "test" ]]; then
  "$RELEASE/.venv/bin/python" "$RELEASE/deploy/seed_demo.py"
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

tls=$(sed -n 's/^TLS_MODE=//p' "$ENVF" | head -n 1)
tls=${tls:-none}
if [[ "$tls" != "none" ]]; then
  echo "TLS_MODE=${tls} 尚未支援。這次只接受 TLS_MODE=none（HTTPS 是 TK-52）。安裝未完成。" >&2
  exit 1
fi
install -m 644 \
  "$RELEASE/deploy/systemd/radio-api.service" \
  "$RELEASE/deploy/systemd/radio-worker.service" \
  "$RELEASE/deploy/systemd/radio-web.service" \
  /etc/systemd/system/
"$PY" "$RELEASE/deploy/nginx/admin_access.py" provision \
  --env-file "$ENVF" \
  --htpasswd /etc/nginx/radio-timeline.htpasswd \
  --allow-file /etc/nginx/snippets/radio-timeline-admin-allow.conf
install -m 644 "$RELEASE/deploy/nginx/admin-auth.conf" /etc/nginx/snippets/radio-timeline-admin-auth.conf
install -m 644 "$RELEASE/deploy/nginx/radio-timeline.conf" /etc/nginx/sites-available/radio-timeline.conf
ln -sf /etc/nginx/sites-available/radio-timeline.conf /etc/nginx/sites-enabled/radio-timeline.conf
rm -f /etc/nginx/sites-enabled/default
nginx -t
systemctl daemon-reload
systemctl enable radio-api radio-worker radio-web nginx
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
  echo "服務已啟動，但是 /api/health 在 60 秒內沒有回 200。安裝未完成。" >&2
  exit 1
fi

if ! bash "$RELEASE/deploy/selftest_stt.sh"; then
  echo "安裝未完成：語音轉文字自檢沒有通過。" >&2
  exit 4
fi

echo "步驟 10：radio-backup.timer 預留，實體腳本是 TK-53，這次不安裝。"
echo "install done: version $(tr -d '[:space:]' < "$RELEASE/VERSION") mode ${EFFECTIVE}"
