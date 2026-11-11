#!/usr/bin/env bash
# radio-timeline VM 安裝／更新腳本（可重跑）。以 root 在 /opt/radio-timeline 執行：
#   sudo bash deploy/install.sh
# 不含 TLS、NAS 掛載、備份。DB 密碼只產生一次，存在 /etc/radio-timeline/env（600）。
# 管理密碼同樣只放該檔：缺少 ADMIN_PASSWORD 時用 openssl rand 寫入，不印出、不輪替既有值。
set -euo pipefail
APP=/opt/radio-timeline
ENVF=/etc/radio-timeline/env
cd "$APP"
chown -R root:root "$APP"; chmod -R a+rX,go-w "$APP"
export DEBIAN_FRONTEND=noninteractive

apt-get install -y -q postgresql nginx apache2-utils openssl python3-venv git ffmpeg curl nodejs npm >/dev/null

id radio >/dev/null 2>&1 || useradd --system --home /var/lib/radio-timeline --shell /usr/sbin/nologin radio
install -d -o radio -g radio -m 755 /audio /var/lib/radio-timeline /var/lib/radio-timeline/audio /var/lib/radio-timeline/hf
install -d -m 755 /etc/radio-timeline

if [ ! -f "$ENVF" ]; then
  pw=$(python3 -c 'import secrets;print(secrets.token_urlsafe(24))')
  umask 077
  cat > "$ENVF" <<EOF
DATABASE_URL=postgresql+psycopg://radio:${pw}@127.0.0.1:5432/radio_timeline
IMPORT_ROOTS=/audio
IMPORT_ALLOWED_BASES=/audio
STORAGE_ROOT=/var/lib/radio-timeline/audio
TRANSCRIBE_ENGINE=faster_whisper
TRANSCRIBE_MODEL=small
TRANSCRIBE_CONCURRENCY=1
HF_HOME=/var/lib/radio-timeline/hf
TZ=Asia/Taipei
EOF
  unset pw
fi
chmod 600 "$ENVF"; chown root:root "$ENVF"
# 舊環境檔只補缺少的鍵，不改既有的 IMPORT_ROOTS 或其他值。
if ! grep -q '^IMPORT_ALLOWED_BASES=' "$ENVF"; then
  printf '\nIMPORT_ALLOWED_BASES=/audio\n' >> "$ENVF"
fi
dbpw=$(sed -n 's#^DATABASE_URL=postgresql+psycopg://radio:\([^@]*\)@.*#\1#p' "$ENVF")

systemctl enable --now postgresql
if ! runuser -u postgres -- psql -tAc "select 1 from pg_roles where rolname='radio'" | grep -q 1; then
  runuser -u postgres -- psql -q -v ON_ERROR_STOP=1 -v pw="$dbpw" <<'SQL'
CREATE ROLE radio LOGIN PASSWORD :'pw';
SQL
fi
runuser -u postgres -- psql -tAc "select 1 from pg_database where datname='radio_timeline'" | grep -q 1 \
  || runuser -u postgres -- createdb -O radio radio_timeline
unset dbpw

# Python 依賴（uv.lock 鎖版本）
[ -x .venv/bin/python ] || python3 -m venv .venv
.venv/bin/pip install -q --upgrade pip uv
UV_PROJECT_ENVIRONMENT="$APP/.venv" .venv/bin/uv sync --frozen --no-dev --extra worker -q

set -a; . "$ENVF"; set +a
unset ADMIN_PASSWORD
.venv/bin/alembic upgrade head
.venv/bin/python deploy/seed_channel.py
.venv/bin/python deploy/seed_demo.py

# faster-whisper small 預先下載
runuser -u radio -- env HF_HOME=/var/lib/radio-timeline/hf "$APP/.venv/bin/python" -c \
  "from faster_whisper import WhisperModel; WhisperModel('small', device='cpu', compute_type='int8')"

# 前端
cd "$APP/web"
npm ci --no-audit --no-fund
API_ORIGIN=http://127.0.0.1:8000 npm run build
chown -R radio:radio .next
cd "$APP"
chown -R root:root "$APP"; chmod -R a+rX,go-w "$APP"

install -m 644 deploy/systemd/radio-*.service /etc/systemd/system/
python3 "$APP/deploy/nginx/admin_access.py" provision \
  --env-file "$ENVF" \
  --htpasswd /etc/nginx/radio-timeline.htpasswd \
  --allow-file /etc/nginx/snippets/radio-timeline-admin-allow.conf
install -m 644 deploy/nginx/admin-auth.conf /etc/nginx/snippets/radio-timeline-admin-auth.conf
install -m 644 deploy/nginx/radio-timeline.conf /etc/nginx/sites-available/radio-timeline.conf
ln -sf /etc/nginx/sites-available/radio-timeline.conf /etc/nginx/sites-enabled/radio-timeline.conf
rm -f /etc/nginx/sites-enabled/default
nginx -t
systemctl daemon-reload
# radio-worker 每日 03:00（Asia/Taipei）清過期音訊，並每 10 分鐘在磁碟 ≥ 85% 時寫 warn。
# 三個服務的 stdout/stderr 進 journald（unit 的 StandardOutput=journal）。不另建 timer、不接外部告警。
# 重跑本腳本只會 daemon-reload 並重啟。
systemctl enable radio-api radio-worker radio-web nginx
systemctl restart radio-api radio-worker radio-web
systemctl reload nginx || systemctl restart nginx
echo "install done: $(cat "$APP/DEPLOYED_COMMIT" 2>/dev/null || git -C "$APP" rev-parse --short HEAD 2>/dev/null || echo unknown)"
