# radio-timeline

公開無線電通聯瀏覽平台（前台主視覺「無線電河道」）。規格見 `docs/`（PRD／SDD／Spec／Task-Inventory）。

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
uv run python -m worker run              # 常駐：匯入每 5 分、轉錄每 10 秒輪詢
uv run python -m worker transcribe-once  # 手動跑一輪轉錄（TRANSCRIBE_CONCURRENCY 預設 1）
uv run python -m worker retry <transcription_id>          # failed → pending，retry_count 歸零
uv run python -m worker retry <transcription_id> --force  # completed 重新轉錄（會覆寫結果）
```

retry 結束碼：0 成功；2 找不到／id 無效；3 狀態不允許（processing、pending、retry_wait）；4 completed 未加 `--force`。
自動重試：第 1 次失敗 1 分鐘後、第 2 次失敗 5 分鐘後重試，第 3 次失敗即 failed；單檔逾時 max(音長×5, 120 秒)。

## 部署與更新（TK-25）

安裝步驟、目錄與服務位置見 [`deploy/VM_SETUP.md`](deploy/VM_SETUP.md)。設定都在 `/etc/radio-timeline/env`（DATABASE_URL、IMPORT_ROOTS、STORAGE_ROOT、TRANSCRIBE_MODEL=small、TRANSCRIBE_CONCURRENCY=1、HF_HOME），改完 `sudo systemctl restart radio-api radio-worker`。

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
