# radio-timeline

公開無線電通聯瀏覽平台。規格見 `docs/`（PRD／SDD／Spec／Task-Inventory）。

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
uv run python deploy/seed_channel.py   # 預建 145mhz／緊急頻道／145 MHz，可重複執行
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
