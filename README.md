# radio-timeline

公開無線電通聯瀏覽平台（前台主視覺「無線電河道」）。規格見 `docs/`（PRD／SDD／Spec／Task-Inventory）。選取已清除音訊時仍顯示逐字稿，並提示「音訊已過期」（時間軸氣泡為虛線）；整段播放不變。

## 目錄
- `api/` FastAPI 服務
- `worker/` 匯入與轉錄 worker
- `web/` Next.js＋TypeScript 前台
- `migrations/` Alembic migration（TK-03）
- `deploy/` systemd／Nginx 設定（TK-02 之後）

## 開發
```
uv sync && uv run ruff check . && uv run python -c "import fastapi"
cd web && npm install && npm run lint && npm run build
```

## 資料庫 migration（TK-03）

```bash
export DATABASE_URL=postgresql+psycopg://radio:***@localhost:5432/radio_timeline
uv run alembic upgrade head    # 建立 Spec 第 4 章全部資料表，settings.audio_retention_days=14
uv run alembic downgrade base  # 回到空資料庫
```

ORM 模型：`api/app/models.py`；migration：`migrations/versions/`。

## 頻道 seed（TK-05）

```bash
uv run python deploy/seed_channel.py   # 預建 145mhz 緊急頻道、144880 國道1號、144860 國道3號、144680 小車俱樂部，可重複執行
uv run python deploy/seed_demo.py      # DEMO 示範文字通聯（無音訊、audio_present=false、逐字稿 completed），可重複執行；每次以「現在」重置時間
```

## 轉錄 worker 與手動重試（TK-13～TK-15）

```bash
uv run python -m worker run              # 常駐：匯入每 5 分、轉錄每 10 秒、每天 03:00（台北）清音訊、每 10 分鐘查磁碟
uv run python -m worker transcribe-once  # 手動跑一輪轉錄（TRANSCRIBE_CONCURRENCY 預設 1）
uv run python -m worker retry <transcription_id>          # failed → pending，retry_count 歸零
uv run python -m worker retry <transcription_id> --force  # completed 重新轉錄（會覆寫結果）
uv run python -m worker purge-once       # 立刻依 audio_retention_days 清一輪過期音訊
```

retry 結束碼：0 成功；2 找不到／id 無效；3 狀態不允許（processing、pending、retry_wait）；4 completed 未加 `--force`。管理 API 的重試見下方 TK-35；CLI 規則不變，作為維運備用。
自動重試：第 1 次失敗 1 分鐘後、第 2 次失敗 5 分鐘後重試，第 3 次失敗即 failed；單檔逾時 max(音長×5, 120 秒)。

## 部署與更新（TK-25）

安裝步驟、目錄與服務位置見 [`deploy/VM_SETUP.md`](deploy/VM_SETUP.md)。設定都在 `/etc/radio-timeline/env`（DATABASE_URL、IMPORT_ROOTS、STORAGE_ROOT、TRANSCRIBE_MODEL=small、TRANSCRIBE_CONCURRENCY=1、HF_HOME、管理端見下節），改完 `sudo systemctl restart radio-api radio-worker`。若改了 `ADMIN_ALLOW_CIDRS` 或管理帳號，再跑一次 `sudo bash deploy/install.sh`（或至少重跑其中的 provision 並 `sudo nginx -t && sudo systemctl reload nginx`）。

## 管理端存取（TK-32，F-016）

`/admin` 與 `/api/admin` 只允許 `ADMIN_ALLOW_CIDRS`（Nginx `allow`／`deny`），並且要 htpasswd basic auth。公開路徑（`/`、`/api/health`、`/api/channels`、`/api/recordings`、音訊）不驗證。清單外的來源 IP 回 403（有沒有帶帳密都一樣）；清單內沒帶帳密回 401。判斷用的是 Nginx 看到的 `$remote_addr`，不採用客戶端自己送的 `X-Forwarded-For`。

| 鍵 | 預設 | 說明 |
|---|---|---|
| `ADMIN_USER` | `admin` | basic auth 使用者。改了之後重跑 install.sh |
| `ADMIN_PASSWORD` | install.sh 以 `openssl rand -base64 24` 產生一次 | 只寫在 `/etc/radio-timeline/env`（600）。已有非空值就不輪替，腳本不印出。請在 VM 上直接看該檔，不要貼到別處 |
| `ADMIN_ALLOW_CIDRS` | `127.0.0.1,::1,192.168.0.0/16,10.0.0.0/8,172.16.0.0/12` | 逗號分隔。含本機、常見家用網段與 VPN（含 WireGuard 常用的 10/8、172.16/12） |

- htpasswd：`/etc/nginx/radio-timeline.htpasswd`（640 `root:www-data`），由 install.sh 從環境檔產生，不進 git。
- allow 清單：`/etc/nginx/snippets/radio-timeline-admin-allow.conf`。
- Nginx 把 `$remote_user` 轉成 `X-Remote-User`。API 的 `require_actor` 讀這個標頭（沒有或空白 → 401 `UNAUTHORIZED`）。沒有應用層帳號表。
- 骨架：`GET /api/admin/whoami` → `{"actor":"<使用者>"}`。`GET /api/admin/audit-logs`（TK-33）可依 `from`／`to`／`action` 查操作紀錄並分頁（`page_size` ≤ 200）。寫入用 `api.app.audit.write_audit`，summary 只存前後值。
- 頻道（TK-34）：`GET /api/admin/channels` 含停用頻道；`POST`、`GET`／`PATCH`／`DELETE /api/admin/channels/{id}`。`channel_key` 存小寫，重複回 409；已有錄音時刪除回 409（請改停用）。成功的新增、修改、刪除各寫一筆 audit。公開 `GET /api/channels` 仍只回啟用頻道。新增或重新啟用後，下一輪匯入會收下先前 `UNKNOWN_CHANNEL`／`CHANNEL_INACTIVE` 的檔案（沿用既有掃描，不改匯入模組）。
- 轉錄（TK-35）：`POST /api/admin/transcriptions/{id}/retry`（`processing` 回 409；其餘重置為 pending、`retry_count` 歸零）。`PATCH /api/admin/segments/{id}` 改句子並以換行重組 `full_text`，空字串回 400，時間戳不可改。`PATCH /api/admin/transcriptions/{id}` 只在沒有句子時改全文，否則 409。兩者寫 audit，summary 不存逐字稿全文，也不留歷程表。
- 保留天數（TK-36）：`GET`／`PUT /api/admin/settings/retention`。整數 1–365，預設 14（`settings.audio_retention_days`）。成功的 PUT 寫 `settings.retention.update`，summary 為 `{"from", "to"}`。
- 音訊清除（TK-39）：`radio-worker` 每天 03:00（Asia/Taipei）刪除 `started_at` 早於現在減保留天數、且 `audio_present` 的內部音訊，設 `audio_present=false`、`audio_purged_at`，逐字稿與匯入目錄原檔保留。每輪一筆 `recording.audio_purged`（actor=`system`）。手動：`python -m worker purge-once`。
- 匯入紀錄（TK-37）：`GET /api/admin/import-jobs?page=1&page_size=50`（`page_size` ≤ 200）。`POST /api/admin/import-jobs` 以 `IMPORT_ROOTS` 手動跑一輪（202）；已有 `running` 回 409。成功觸發寫 `import.manual_trigger`。
- 管理介面（TK-38）：`/admin` 桌面頁（頻道、轉錄、保留天數、匯入紀錄、操作紀錄），文案為繁體中文，時間顯示台北。頁面只呼叫同源 `/api/admin/*`（驗證仍由 Nginx basic auth 負責）。公開河道頁不變。
- 監控（TK-41）：`GET /api/health` 回 `db`、`disk_used_pct`、`queue.pending`／`failed`、`last_import_at`。磁碟 ≥ 85% 時 `status` 為 `warn`（仍 200）；DB 失敗為 503 `status=error`。`radio-worker` 每 10 分鐘再查一次磁碟，達門檻寫 warn 到 journald（`journalctl -u radio-api -u radio-worker -u radio-web`）。沒有接 email／LINE 等外部告警。

### 手動更新

```bash
cd /opt/radio-timeline
sudo git pull                          # 或以 git archive 覆蓋程式碼
sudo bash deploy/install.sh            # 會做 uv sync、alembic upgrade head、seed、npm ci/build、重啟三服務
# 只想手動跑其中幾步：
sudo bash -c 'set -a; . /etc/radio-timeline/env; set +a; .venv/bin/alembic upgrade head'
sudo systemctl restart radio-api radio-worker radio-web
curl -s localhost/api/health            # 應回 200
```

### 營運指令（VM 上）

```bash
# 環境檔是 600 root，所以由 root 讀取後以 radio 身分執行：
sudo bash -c 'set -a; . /etc/radio-timeline/env; set +a; cd /opt/radio-timeline; runuser -u radio -- env DATABASE_URL="$DATABASE_URL" IMPORT_ROOTS="$IMPORT_ROOTS" STORAGE_ROOT="$STORAGE_ROOT" HF_HOME="$HF_HOME" .venv/bin/python -m worker import-once'
# retry 同理：python -m worker retry <transcription_id> [--force]
journalctl -u radio-worker -f
```

### 磁碟估算
14 天保留約 70GB，正式環境建議預留 150GB 以上。目前測試 VM 只有 47GB／3.8GB RAM，僅供功能測試。
