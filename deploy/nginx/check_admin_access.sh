#!/usr/bin/env bash
# T-029／T-030：臨時 Nginx（高埠），不改系統站台、不印出密碼。
# 來源 IP 不在 allow 清單 → /admin 與 /api/admin 403；在清單內但沒有 Authorization → 401。
# 需要：nginx、htpasswd、openssl、python3、已 sync 的 .venv。
# 沒有 DATABASE_URL 時，會在本機 PostgreSQL 建 radio_timeline_tk32 並 migrate（只為了 /api/health 200）。
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
NGINX_PORT=${NGINX_PORT:-8873}
API_PORT=${API_PORT:-8874}
WEB_PORT=${WEB_PORT:-8875}
TMP=$(mktemp -d)
API_PID=""
WEB_PID=""
DB_PW=""

cleanup() {
  if [ -f "$TMP/nginx.pid" ]; then
    nginx -s stop -c "$TMP/nginx.conf" -p "$TMP" >/dev/null 2>&1 || true
  fi
  if [ -n "$API_PID" ]; then kill "$API_PID" >/dev/null 2>&1 || true; fi
  if [ -n "$WEB_PID" ]; then kill "$WEB_PID" >/dev/null 2>&1 || true; fi
  rm -rf "$TMP"
}
trap cleanup EXIT

scrub() {
  local file="$1"
  [ -f "$file" ] || return 0
  DB_PW="${DB_PW:-}" ADMIN_PW="${ADMIN_PW:-}" LOG="$file" python3 - <<'PY'
import os
from pathlib import Path
text = Path(os.environ["LOG"]).read_text(errors="replace")
for key in ("DB_PW", "ADMIN_PW"):
    secret = os.environ.get(key) or ""
    if secret:
        text = text.replace(secret, "***")
print(text[-4000:])
PY
}

fail() {
  echo "FAIL: $*" >&2
  scrub "$TMP/error.log" >&2 || true
  scrub "$TMP/api.log" >&2 || true
  scrub "$TMP/psql.err" >&2 || true
  scrub "$TMP/alembic.log" >&2 || true
  exit 1
}

expect() {
  local want="$1" path="$2"
  shift 2
  local got
  got=$(curl -sS -o "$TMP/body" -D "$TMP/hdr" -w '%{http_code}' "$@" \
    "http://127.0.0.1:${NGINX_PORT}${path}") || fail "curl $path"
  if [ "$got" != "$want" ]; then
    echo "FAIL $path expected $want got $got" >&2
    head -n 8 "$TMP/hdr" >&2 || true
    fail "status $path"
  fi
}

bootstrap_db() {
  command -v psql >/dev/null || fail "psql not found and DATABASE_URL is unset"
  pg_isready -q || fail "postgres is not ready and DATABASE_URL is unset"
  DB_PW=$(openssl rand -hex 18)
  local enc
  DB_PW="$DB_PW" python3 - <<'PY' | sudo -u postgres psql -q -v ON_ERROR_STOP=1 -f - \
    >"$TMP/psql.out" 2>"$TMP/psql.err" || fail "create db role"
import os
pw = os.environ["DB_PW"]
if "'" in pw or not pw:
    raise SystemExit("unexpected generated db password")
print(f"""
DO $$
BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'rt_tk32') THEN
    CREATE ROLE rt_tk32 LOGIN PASSWORD '{pw}';
  ELSE
    ALTER ROLE rt_tk32 PASSWORD '{pw}';
  END IF;
END
$$;
""")
PY
  sudo -u postgres psql -tAc "SELECT 1 FROM pg_database WHERE datname='radio_timeline_tk32'" | grep -q 1 \
    || sudo -u postgres createdb -O rt_tk32 radio_timeline_tk32
  enc=$(DB_PW="$DB_PW" python3 -c 'import os,urllib.parse; print(urllib.parse.quote(os.environ["DB_PW"], safe=""))')
  DATABASE_URL="postgresql+psycopg://rt_tk32:${enc}@127.0.0.1:5432/radio_timeline_tk32"
  export DATABASE_URL
  (cd "$ROOT" && "$ROOT/.venv/bin/alembic" upgrade head >"$TMP/alembic.log" 2>&1) \
    || fail "alembic upgrade failed"
}

[ -x "$ROOT/.venv/bin/python" ] || fail "missing $ROOT/.venv (uv sync first)"
command -v nginx >/dev/null || fail "nginx not found"
command -v htpasswd >/dev/null || fail "htpasswd not found"

if [ -z "${DATABASE_URL:-}" ]; then
  bootstrap_db
fi

mkdir -p "$TMP/www" "$TMP/client_body" "$TMP/proxy" "$TMP/fastcgi" "$TMP/uwsgi" "$TMP/scgi"
ADMIN_PW=$(openssl rand -base64 18)
htpasswd -Bc -i "$TMP/htpasswd" ops <<<"$ADMIN_PW" >/dev/null
printf 'machine 127.0.0.1 login ops password %s\n' "$ADMIN_PW" > "$TMP/netrc"
printf 'machine 127.0.0.1 login ops password wrong-password\n' > "$TMP/badnetrc"
chmod 600 "$TMP/netrc" "$TMP/badnetrc"

python3 "$ROOT/deploy/nginx/admin_access.py" render '10.255.255.0/24' > "$TMP/allow.conf"
sed \
  -e "s#listen 80 default_server;#listen 127.0.0.1:${NGINX_PORT};#" \
  -e '/listen \[::\]:80 default_server;/d' \
  -e "s#/etc/nginx/snippets/radio-timeline-admin-auth.conf#${TMP}/admin-auth.conf#" \
  -e "s#http://127.0.0.1:8000#http://127.0.0.1:${API_PORT}#g" \
  -e "s#http://127.0.0.1:3000#http://127.0.0.1:${WEB_PORT}#g" \
  "$ROOT/deploy/nginx/radio-timeline.conf" > "$TMP/server.conf"
sed \
  -e "s#/etc/nginx/snippets/radio-timeline-admin-allow.conf#${TMP}/allow.conf#" \
  -e "s#/etc/nginx/radio-timeline.htpasswd#${TMP}/htpasswd#" \
  "$ROOT/deploy/nginx/admin-auth.conf" > "$TMP/admin-auth.conf"

cat > "$TMP/nginx.conf" <<EOF
worker_processes 1;
error_log ${TMP}/error.log info;
pid ${TMP}/nginx.pid;
events { worker_connections 64; }
http {
  access_log ${TMP}/access.log;
  client_body_temp_path ${TMP}/client_body;
  proxy_temp_path ${TMP}/proxy;
  fastcgi_temp_path ${TMP}/fastcgi;
  uwsgi_temp_path ${TMP}/uwsgi;
  scgi_temp_path ${TMP}/scgi;
  include ${TMP}/server.conf;
}
EOF

(
  cd "$ROOT"
  exec "$ROOT/.venv/bin/python" -m uvicorn api.app.main:app \
    --host 127.0.0.1 --port "$API_PORT" --proxy-headers
) >"$TMP/api.log" 2>&1 &
API_PID=$!
python3 -m http.server "$WEB_PORT" --bind 127.0.0.1 --directory "$TMP/www" >"$TMP/web.log" 2>&1 &
WEB_PID=$!

ready=0
for _ in $(seq 1 50); do
  if curl -sf -o /dev/null -H 'X-Remote-User: ops' "http://127.0.0.1:${API_PORT}/api/admin/whoami"; then
    ready=1
    break
  fi
  sleep 0.1
done
[ "$ready" = 1 ] || fail "api did not become ready"

nginx -t -c "$TMP/nginx.conf" -p "$TMP" >/dev/null
nginx -c "$TMP/nginx.conf" -p "$TMP"

echo "T-029 allow=10.255.255.0/24 (this host is outside)"
expect 403 /admin
expect 403 /admin/
expect 403 /api/admin
expect 403 /api/admin/
expect 403 /api/admin/whoami
expect 403 /api/admin/whoami --netrc-file "$TMP/netrc"
expect 200 /api/health
python3 -c 'import json,sys; b=json.load(open(sys.argv[1])); assert b["db"]=="ok"' "$TMP/body"
expect 200 /api/channels
expect 200 /
expect 404 /api/administrator
expect 404 /administrator

echo "T-030 allow=127.0.0.1"
python3 "$ROOT/deploy/nginx/admin_access.py" render '127.0.0.1' > "$TMP/allow.conf"
nginx -s reload -c "$TMP/nginx.conf" -p "$TMP"
sleep 0.3

expect 401 /admin
expect 401 /admin/
expect 401 /api/admin
expect 401 /api/admin/whoami
grep -qi 'www-authenticate: basic realm="radio-timeline admin"' "$TMP/hdr" \
  || fail "missing www-authenticate"
expect 401 /api/admin/whoami --netrc-file "$TMP/badnetrc"
expect 200 /api/admin/whoami --netrc-file "$TMP/netrc"
python3 -c 'import json,sys; assert json.load(open(sys.argv[1]))=={"actor":"ops"}' "$TMP/body"
expect 200 /api/admin/whoami --netrc-file "$TMP/netrc" -H 'X-Remote-User: hacker'
python3 -c 'import json,sys; assert json.load(open(sys.argv[1]))=={"actor":"ops"}' "$TMP/body"
expect 404 /admin --netrc-file "$TMP/netrc"
expect 404 /api/admin/settings --netrc-file "$TMP/netrc"
expect 401 /api/admin/settings
expect 200 /api/health
expect 200 /api/channels
expect 200 /
expect 404 /api/administrator
expect 404 /administrator
curl -sS "http://127.0.0.1:${NGINX_PORT}/api/health" -o "$TMP/health.json"
python3 -c 'import json,sys; b=json.load(open(sys.argv[1])); assert b.get("status") in ("ok","warn") and b["db"]=="ok"' \
  "$TMP/health.json"

echo "T-029/T-030 ok"
