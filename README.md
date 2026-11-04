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
