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
