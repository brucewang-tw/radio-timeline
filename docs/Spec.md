# Spec｜radio-timeline 執行規格文件

- 文件版本：0.4（定稿）
- 日期：2026-11-04
- 狀態：定稿（待 Bruce 下達開發指示）
- 對應：PRD 0.4、SDD 0.3

## 1. 目的

將 PRD／SDD 轉為可實作、可測試的規格與開發任務。三份文件定稿前不開發。

## 2. 功能清單

| ID | 模組 | 功能 | 優先級 |
|---|---|---|---|
| F-001 | 前台 | 首頁預設最近 6 小時 | P0 |
| F-002 | 時間軸 | 固定泳道＋混合式通聯區塊 | P0 |
| F-003 | 時間軸 | 縮放、區間選取 | P0 |
| F-004 | 篩選 | 頻道篩選、日期篩選（無搜尋） | P0 |
| F-005 | 逐字稿 | 完整逐字稿卡片 | P0 |
| F-006 | 播放 | 點句子播放 | P0 |
| F-007 | 轉錄 | 完成自動公開 | P0 |
| F-008 | 匯入 | 定期掃描、解析、去重、整理 | P0 |
| F-009 | 轉錄 | 佇列、自動重試、手動重試 | P0 |
| F-010 | 管理 | 頻道 CRUD | P0 |
| F-011 | 管理 | 保留天數設定 | P0 |
| F-012 | 管理 | 編輯轉錄文字（無歷程） | P0 |
| F-013 | 管理 | audit log 查詢 | P0 |
| F-014 | 生命週期 | 到期清除音訊、保留文字 | P0 |
| F-015 | 前台 | 輪詢更新（10 分鐘，Q-06） | P0 |
| F-016 | 安全 | 管理端僅內網＋驗證 | P0 |
| F-017 | 維運 | health、日誌、磁碟告警 | P0 |
| F-018 | 部署 | 打包、安裝、升級、備份、還原（後續階段，Q-03／Q-09） | P2 |
| F-019 | 前台 | 手機基本支援 | P1 |

## 3. 共用約定

- 時間：DB 與 API 一律 UTC，ISO 8601（`2026-11-04T09:00:00Z`）；前端顯示 Asia/Taipei。
- ID：UUID v4 字串。
- 統一錯誤格式：

```json
{ "error": { "code": "VALIDATION_ERROR", "message": "retention_days 必須介於 1 到 365", "details": { "field": "retention_days" } } }
```

| HTTP | code | 用途 |
|---|---|---|
| 400 | VALIDATION_ERROR | 參數錯誤 |
| 401 | UNAUTHORIZED | 未驗證（管理端） |
| 403 | FORBIDDEN | 非內網來源 |
| 404 | NOT_FOUND | 資源不存在 |
| 409 | CONFLICT | 狀態衝突（如重試中再重試、頻道 key 重複） |
| 410 | AUDIO_EXPIRED | 音訊已清除 |
| 416 | RANGE_NOT_SATISFIABLE | Range 錯誤 |
| 500 | INTERNAL_ERROR | 伺服器錯誤 |

## 4. 資料表

### 4.1 channels

| 欄位 | 型別 | 說明 |
|---|---|---|
| id | uuid PK | |
| channel_key | varchar(32) UNIQUE NOT NULL | 頻道代號，`^[a-z0-9]{1,32}$`，對應檔名前綴（存小寫） |
| name | varchar(100) NOT NULL | 顯示名稱 |
| frequency_mhz | numeric(9,4) NULL | 頻率 |
| description | text NULL | |
| sort_order | int NOT NULL DEFAULT 0 | 泳道順序 |
| is_active | boolean NOT NULL DEFAULT true | 停用則前台不顯示、匯入跳過 |
| created_at / updated_at | timestamptz NOT NULL | |

刪除：有 recordings 時禁止硬刪除（409），應改停用。

### 4.2 recordings

| 欄位 | 型別 | 說明 |
|---|---|---|
| id | uuid PK | |
| channel_id | uuid FK→channels NOT NULL | |
| source_type | varchar(32) NOT NULL DEFAULT 'ymd_channel_time' | 解析規則（來源擴充，如日後 `rtlsdr_airband`） |
| source_path | text NOT NULL | 原始路徑 |
| file_size | bigint NOT NULL | bytes |
| file_mtime | timestamptz NOT NULL | |
| content_hash | char(64) UNIQUE NOT NULL | SHA-256 |
| storage_key | text NOT NULL | 內部儲存相對路徑 |
| started_at | timestamptz NOT NULL | |
| ended_at | timestamptz NOT NULL | started_at + duration |
| duration_ms | int NOT NULL | |
| status | varchar(16) NOT NULL | 見 5.1 |
| audio_present | boolean NOT NULL DEFAULT true | |
| audio_purged_at | timestamptz NULL | |
| import_job_id | uuid FK→import_jobs NULL | |
| created_at / updated_at | timestamptz NOT NULL | |

索引：`UNIQUE(channel_id, started_at)`、`(started_at)`、`UNIQUE(content_hash)`、`(source_path, file_size, file_mtime)`、`(audio_present, started_at)`。

### 4.3 transcriptions

| 欄位 | 型別 | 說明 |
|---|---|---|
| id | uuid PK | |
| recording_id | uuid FK UNIQUE NOT NULL | 一對一 |
| status | varchar(16) NOT NULL | 見 5.2 |
| full_text | text NULL | |
| language | varchar(8) NULL | 如 `zh` |
| engine | varchar(64) NULL | 如 `faster-whisper:small` |
| retry_count | int NOT NULL DEFAULT 0 | |
| next_retry_at | timestamptz NULL | |
| last_error | text NULL | |
| completed_at | timestamptz NULL | |
| edited_at | timestamptz NULL | 最後人工修改時間（無歷程） |
| created_at / updated_at | timestamptz NOT NULL | |

索引：`(status, next_retry_at)`。

### 4.4 transcription_segments

| 欄位 | 型別 | 說明 |
|---|---|---|
| id | uuid PK | |
| transcription_id | uuid FK NOT NULL ON DELETE CASCADE | |
| sequence | int NOT NULL | 0 起 |
| start_ms | int NOT NULL | 相對錄音起點 |
| end_ms | int NOT NULL | > start_ms |
| text | text NOT NULL | |

索引：`UNIQUE(transcription_id, sequence)`。

### 4.5 import_jobs

| 欄位 | 型別 | 說明 |
|---|---|---|
| id | uuid PK | |
| trigger | varchar(16) NOT NULL | `schedule`／`manual` |
| status | varchar(16) NOT NULL | 見 5.3 |
| scan_roots | text[] NOT NULL | |
| started_at / finished_at | timestamptz | |
| files_seen / files_imported / files_skipped / files_failed | int NOT NULL DEFAULT 0 | |
| errors | jsonb NOT NULL DEFAULT '[]' | `[{path, reason}]`，最多保留 200 筆 |

索引：`(started_at DESC)`。

### 4.6 settings

| 欄位 | 型別 |
|---|---|
| key | varchar(64) PK |
| value | jsonb NOT NULL |
| updated_at | timestamptz NOT NULL |
| updated_by | varchar(64) NULL |

初始：`audio_retention_days = 14`（Q-07 已確認）。

### 4.7 audit_log

| 欄位 | 型別 | 說明 |
|---|---|---|
| id | bigserial PK | |
| occurred_at | timestamptz NOT NULL | |
| actor | varchar(64) NOT NULL | 管理者名稱或 `system` |
| action | varchar(64) NOT NULL | 見下 |
| target_type | varchar(32) NOT NULL | |
| target_id | varchar(64) NULL | |
| summary | jsonb NOT NULL DEFAULT '{}' | 前後值摘要（不存全文 diff） |
| source_ip | inet NULL | |

action 列舉：`channel.create`、`channel.update`、`channel.delete`、`settings.retention.update`、`transcription.edit`、`transcription.retry`、`import.manual_trigger`、`recording.audio_purged`（system，每次排程彙總一筆）。
索引：`(occurred_at DESC)`、`(action, occurred_at DESC)`。保留：長期。

## 5. 狀態機

### 5.1 recordings.status

`imported` → `ready`（轉錄完成）
`imported` → `error`（音訊無法讀取，不可轉錄）
音訊清除不改 status，只改 `audio_present=false`。

### 5.2 transcriptions.status

```
pending → processing → completed
processing → retry_wait（失敗且 retry_count < 3）→ pending（到 next_retry_at）
processing → failed（retry_count 達 3）
failed / completed → pending（管理者手動重試；retry_count 歸零）
```

- 公開 API 只回傳 `completed`。
- `processing` 時手動重試 → 409。
- 已 `completed` 重新轉錄會覆寫人工修改（UI 需二次確認）。

### 5.3 import_jobs.status

`running` → `succeeded`｜`partial`（有失敗檔）｜`failed`（整體錯誤，如掛載點不存在）
同時間僅允許一個 running；手動觸發時已有 running → 409。

## 6. 匯入規格

### 6.1 命名格式（Q-05 已確認）

- 路徑：`{IMPORT_ROOT}/YYYY/MM/DD/{channel_key}_{YYYYMMDD}_{HHMMSS}.mp3`（預設 `IMPORT_ROOTS=/audio`）。
- 檔名正則（不分大小寫）：`^([A-Za-z0-9]{1,32})_(\d{8})_(\d{6})\.mp3$`。
- 時間為 Asia/Taipei（UTC+8），轉 UTC 存 `started_at`；`ended_at = started_at + duration_ms`。
- 錄音端寫入中用 `.tmp`／`.part`，完成後改名 `.mp3`。

### 6.2 流程

1. 遞迴掃描 `IMPORT_ROOTS` 下 `*.mp3`；`.tmp`、`.part`、其他副檔名忽略（不記錯誤）。
2. 跳過 mtime 距今 < 60 秒的檔（保險，防錄音端未改名即寫入）。
3. 快速比對 `(source_path, file_size, file_mtime)` 已存在 → skip。
4. 檔名不符正則 → `BAD_FILENAME`；日期／時間不合法（如 20261332、256000）→ `INVALID_TIMESTAMP`；不匯入。
5. 目錄 `YYYY/MM/DD` 與檔名日期不符 → 以檔名為準照常匯入，errors 記 `DIR_DATE_MISMATCH`（警告；R-01 已確認）。
6. `channel_key` 轉小寫查 channels：不存在 → `UNKNOWN_CHANNEL`；停用 → `CHANNEL_INACTIVE`；不匯入、原檔不動。管理者新增／啟用頻道後，下一輪掃描自動匯入。
7. 計算 SHA-256；`content_hash` 已存在 → skip（路徑不同則更新 source_path）。
8. 同頻道同 `started_at` 已有不同內容 → `DUPLICATE_TIMESTAMP`，不匯入，待管理者處理（R-02 已確認）。
9. ffprobe 取 duration；失敗或為 0 → `INVALID_AUDIO`。
10. 複製至 `{STORAGE_ROOT}/{channel_id}/{YYYY}/{MM}/{DD}/{recording_id}.mp3`（日期以 Asia/Taipei）。原檔保留（Q-15 已確認）。
11. 寫 recording（imported）＋ transcription（pending）。

- 失敗檔不寫 recording，每輪重新嘗試；同一路徑同一 reason 在 errors 中每輪僅記一筆。
- errors reason 列舉：`BAD_FILENAME`、`INVALID_TIMESTAMP`、`DIR_DATE_MISMATCH`（警告）、`UNKNOWN_CHANNEL`、`CHANNEL_INACTIVE`、`DUPLICATE_TIMESTAMP`、`INVALID_AUDIO`、`IO_ERROR`。
- 有錯誤（警告除外）→ import_job `partial`。

## 7. API

### 7.1 公開

**GET /api/health** → 200

```json
{ "status": "ok", "db": "ok", "disk_used_pct": 42.1, "queue": { "pending": 3, "failed": 0 }, "last_import_at": "2026-11-04T08:55:00Z" }
```

磁碟 ≥ 85% → `status: "warn"`；DB 失敗 → 503 `status: "error"`。

**GET /api/channels** → 200（僅 is_active）

```json
{ "items": [ { "id": "uuid", "channel_key": "twr", "name": "塔台", "frequency_mhz": 118.1, "sort_order": 1 } ] }
```

**GET /api/recordings?from=&to=&channel_ids=a,b**

- from/to 預設 now-6h／now；跨度上限 7 天→ 超過 400。
- 日期篩選由前端轉為 from/to。

```json
{ "from": "2026-11-04T03:00:00Z", "to": "2026-11-04T09:00:00Z",
  "items": [ { "id": "uuid", "channel_id": "uuid", "started_at": "...", "ended_at": "...", "duration_ms": 8200,
               "audio_present": true, "has_transcription": true, "preview": "塔台，華航..." } ] }
```

`has_transcription` 僅在 completed 時為 true；未完成錄音仍顯示區塊（標示「轉錄中」）。

**GET /api/recordings/{id}/transcription** → 200／404（不存在或未完成）

```json
{ "recording_id": "uuid", "status": "completed", "full_text": "...", "edited_at": null,
  "segments": [ { "id": "uuid", "sequence": 0, "start_ms": 0, "end_ms": 2300, "text": "..." } ] }
```

**GET /api/recordings/{id}/audio**

- 200／206（Range），`Content-Type: audio/mpeg`、`Content-Disposition: inline`、`Accept-Ranges: bytes`。
- 已清除 → 410 AUDIO_EXPIRED；不存在 → 404；Range 錯 → 416。

### 7.2 管理（`/api/admin/*`，內網＋驗證）

**GET /api/admin/channels** → 含停用頻道。
**POST /api/admin/channels**

```json
{ "channel_key": "twr", "name": "塔台", "frequency_mhz": 118.1, "description": null, "sort_order": 1, "is_active": true }
```

→ 201 回傳物件；key 重複 → 409。
**GET /api/admin/channels/{id}** → 200／404。
**PATCH /api/admin/channels/{id}** → 部分欄位 → 200。
**DELETE /api/admin/channels/{id}** → 204；有 recordings → 409。

**POST /api/admin/transcriptions/{id}/retry** → 202

```json
{ "id": "uuid", "status": "pending", "retry_count": 0 }
```

processing 中 → 409。

**PATCH /api/admin/transcriptions/{id}**（僅用於 segments 為空時直接改全文；有 segments 時回 409，請改用 segment 端點）

```json
{ "full_text": "..." }
```

**PATCH /api/admin/segments/{id}**

```json
{ "text": "修正後文字" }
```

→ 200 回傳 segment；同時重組 full_text（segments 以換行串接）、設 edited_at；空字串 → 400；時間戳不可改。

**GET /api/admin/settings/retention** → `{ "retention_days": 14, "min": 1, "max": 365, "updated_at": "...", "updated_by": "admin" }`
**PUT /api/admin/settings/retention** → `{ "retention_days": 45 }` → 200；超範圍或非整數 → 400。

**GET /api/admin/audit-logs?from=&to=&action=&page=1&page_size=50**（page_size ≤ 200）

```json
{ "items": [ { "id": 1, "occurred_at": "...", "actor": "admin", "action": "settings.retention.update",
               "target_type": "settings", "target_id": "audio_retention_days", "summary": { "from": 14, "to": 45 }, "source_ip": "10.0.0.5" } ],
  "page": 1, "page_size": 50, "total": 1 }
```

**GET /api/admin/import-jobs?page=1** → 列表；**POST /api/admin/import-jobs** → 202 手動觸發；已有 running → 409。

## 8. 轉錄規格

- 引擎：faster-whisper 本機 CPU（Q-02 已確認），`small` 起步、可升 `medium`，int8，`language=zh`；以介面抽象，雲端 API 為備案（`TRANSCRIBE_ENGINE=faster_whisper|cloud`）。
- 輸出轉繁體（OpenCC s2twp）。
- 切句：以引擎 segment 為基礎；遇句末標點（。！？）切；停頓 > 400ms 切；單句 > 12 秒強制切。
- 時間戳：整數毫秒、相對錄音起點；`0 ≤ start_ms < end_ms ≤ duration_ms`；相鄰句不重疊（重疊時以前句 end 截斷）。
- 空白結果（無語音）：status=completed、full_text=""、segments=[]；前台顯示「無可辨識語音」。
- Worker 並行數：1（5500U），可設定。
- 單檔逾時：音長 × 5 或至少 120 秒，逾時視為失敗。

## 9. 排程規格

| 工作 | 頻率（定案） | 說明 |
|---|---|---|
| 匯入掃描 | 每 5 分鐘 | 已有 running 則跳過 |
| 轉錄 worker | 常駐，每 10 秒輪詢佇列 | 含 retry_wait 到期 |
| 音訊清除 | 每日 03:00（Asia/Taipei） | `started_at < now - retention_days` 且 audio_present |
| 磁碟檢查 | 每 10 分鐘 | ≥ 85% 寫 warn log |

自動重試間隔：第 1 次失敗後 1 分鐘、第 2 次失敗後 5 分鐘；第 3 次失敗即 `failed`（Q-14 已確認；P-05 於 2026-11-04 由 Bruce 確認「第 3 次失敗就標為 failed」，原列的 15 分鐘間隔不使用）。磁碟門檻 85%（Q-16）、清除 03:00（Q-08）、掃描 5 分鐘（Q-15）已確認。

## 10. 保留天數

- 合法範圍：整數 1–365；預設 14（Q-07 已確認）。
- 生效：下次清除排程以「當前天數」判斷，不回溯重算欄位；調長不能救回已清除音訊（UI 提示）。

## 11. 部署

### 11.1 首版：Proxmox VM＋systemd（Q-03 已確認首版不打包）

- 服務：系統 `nginx`、`postgresql`；systemd `radio-api`、`radio-worker`、`radio-web`。
- 設定檔 `/etc/radio-timeline/env`：`IMPORT_ROOTS=/audio`、`STORAGE_ROOT`、`ADMIN_ALLOW_CIDRS`、`TZ_DISPLAY=Asia/Taipei`、`TRANSCRIBE_ENGINE`、`TRANSCRIBE_MODEL=small`、`DATABASE_URL`。
- 管理帳密：Nginx `htpasswd`（Q-04）；Nginx 轉送 `X-Remote-User` 給 API 作 audit actor。
- 更新：手動 `git pull` → migration → `systemctl restart`；步驟寫在 README。
- 驗收：VM 上服務開機自啟、health 200。

### 11.2 後續階段：打包、備份、還原（延後，測試穩定後再評估；Q-03、Q-09）

以下為原設計，首版不做：

- 服務：`nginx`、`web`、`api`、`worker`、`db`。
- 交付物：`docker-compose.yml`、`.env.example`、`scripts/install.sh`、`upgrade.sh`、`backup.sh`、`restore.sh`、`README`。
- install：檢查 Docker、建立目錄、產生 .env、啟動、執行 migration、健康檢查通過。
- upgrade（手動）：先 backup → 拉新版本 → migration → 重啟 → health。
- backup：`pg_dump` + `.env` + 音訊目錄 rsync 到 `BACKUP_ROOT/{timestamp}`；保留 14 份（後續階段再定）。
- restore：指定 timestamp → 停服務 → 還原 DB 與檔案 → 啟動 → health。
- 驗收：在乾淨 Proxmox VM 上從交付物 30 分鐘內完成部署。

## 12. 前端規格

### 12.1 版面（電腦優先）

- 上方：日期選擇（預設今天）、快捷「最近 6 小時」、頻道多選、更新時間顯示。
- 中央：水平時間軸，左側固定泳道標籤（依 sort_order）。
- 下方／右側：逐字稿卡片＋播放器。

### 12.2 混合式通聯區塊

- 每個 recording 為一區塊，寬度 = 時長。
- 同泳道相鄰間隔 < N 像素（隨縮放）時合併為群組區塊，顯示數量；點群組 → 放大至該範圍或列出清單。
- 狀態樣式：已轉錄／轉錄中／音訊已過期。

### 12.3 縮放與區間

- 滾輪／按鈕縮放：15 分鐘 ~ 24 小時視窗。
- 拖曳選區間 → 重新查詢。

### 12.4 逐字稿與播放

- 句子為可點元素，hover 高亮；播放中句子高亮。
- 點句 → seek start_ms、播至 end_ms 停止（Q-13 已確認）。
- 410 時顯示「音訊已過期」，文字照常。
- 無下載按鈕；`<audio controlsList="nodownload">`。

### 12.5 更新

- 輪詢 `GET /api/recordings` 每 10 分鐘（Q-06 已確認）；保留篩選／縮放／選取狀態；失敗時下次再試並顯示「更新失敗」。

### 12.6 手機基本支援

- 寬 < 768px：泳道垂直捲動、時間軸橫向捲動；逐字稿全寬卡片；可篩選與播放。

### 12.7 管理介面（/admin）

- 頁面：頻道、轉錄（列出 failed／最近，可重試、編輯句子）、保留設定、匯入紀錄、操作紀錄。

## 13. 測試案例

| ID | 情境 | 預期 |
|---|---|---|
| T-001 | 未登入開首頁 | 可瀏覽 |
| T-002 | 初次載入 | 最近 6 小時 |
| T-003 | 多頻道 | 固定泳道依 sort_order |
| T-004 | 密集通聯縮小 | 合併群組區塊；放大後展開 |
| T-005 | 選區間／日期 | 僅該範圍 |
| T-006 | 篩選頻道 | 僅選取頻道 |
| T-007 | 頁面搜尋功能 | 不存在 |
| T-008 | 轉錄未完成 | 區塊顯示轉錄中，無逐字稿 |
| T-009 | 轉錄完成 | 下次輪詢自動出現 |
| T-010 | 點句子 | 從 start_ms 播放、end_ms 停止 |
| T-011 | 音訊已清除 | 410，文字可讀，提示過期 |
| T-012 | 下載 | 無入口；Content-Disposition inline |
| T-013 | 新 MP3 放入 | 下次掃描匯入 |
| T-014 | 同檔重掃 | skip，不重複 |
| T-015 | 同內容不同路徑 | 依 hash skip，更新路徑 |
| T-016 | 寫入中檔案（<60s） | 本輪跳過 |
| T-017 | 未知頻道檔名 | 記 UNKNOWN_CHANNEL，不匯入 |
| T-018 | 損壞 MP3 | INVALID_AUDIO |
| T-019 | 轉錄失敗 1 次 | retry_wait，1 分鐘後重試 |
| T-020 | 連續失敗 3 次 | failed |
| T-021 | 手動重試 failed | pending、retry_count=0、audit |
| T-022 | processing 中重試 | 409 |
| T-023 | 編輯句子 | text 更新、full_text 重組、edited_at、audit；無歷程表 |
| T-024 | 編輯空字串 | 400 |
| T-025 | 頻道 CRUD | 成功並寫 audit；key 重複 409 |
| T-026 | 刪除有錄音頻道 | 409 |
| T-027 | 保留天數 0／366／"a" | 400 |
| T-028 | 保留天數 14→7 | 下次排程清除 > 7 天音訊，逐字稿保留 |
| T-029 | 公網存取 /admin | 403 |
| T-030 | 內網未驗證 | 401 |
| T-031 | audit log 篩選 action | 正確分頁 |
| T-032 | health | 正常 ok；磁碟 ≥85% warn；DB 斷 503 |
| T-033 | （後續階段）backup → restore 到新 VM | 資料一致、服務正常 |
| T-034 | （後續階段）upgrade 腳本 | 先備份、migration 成功、資料保留 |
| T-035 | 手機 375px | 可瀏覽、篩選、播放 |
| T-036 | `twr_20261104_093015.mp3` 放入 `/audio/2026/11/04/` | 匯入，started_at=2026-11-04T01:30:15Z |
| T-037 | `.part`／`.tmp` 檔 | 忽略，不記錯誤；改名 .mp3 後下輪匯入 |
| T-038 | 檔名 `abc.mp3`／`twr-20261104.mp3` | BAD_FILENAME，不匯入 |
| T-039 | 檔名時間 `20261332_256000` | INVALID_TIMESTAMP |
| T-040 | 目錄日期與檔名不符 | 依檔名匯入，記 DIR_DATE_MISMATCH |
| T-041 | 未知頻道代號，之後後台新增該頻道 | 先 UNKNOWN_CHANNEL；新增後下輪自動匯入 |
| T-042 | 頻道代號大寫 `TWR_...` | 對應 channel_key `twr` |
| T-043 | 同頻道同時間、內容不同 | DUPLICATE_TIMESTAMP，不匯入 |
| T-044 | 新設定預設保留天數 | 14 |
| T-045 | VM 重開機 | systemd 服務自動啟動，health 200 |

## 14. 開發任務與里程碑（Bruce 下達開發指示後才開始）

| 里程碑 | 任務 | 驗收 |
|---|---|---|
| M0 準備 | 倉庫 `brucewang-tw/radio-timeline`（已建立）、Proxmox VM 安裝 PostgreSQL／Nginx／ffmpeg、systemd 骨架、CI lint | VM 上 health 200；T-045 |
| M1 資料與匯入 | DB migration（4 章全表）、匯入服務（6 章）、import_jobs、管理匯入 API | T-013–T-018、T-036–T-043 |
| M2 轉錄 | worker、引擎介面、切句、重試、OpenCC | T-019–T-022；樣本音檔產出繁中逐字稿 |
| M3 公開 API＋播放 | 7.1 全端點、Range、410 | T-011、T-012、API 合約測試 |
| M4 前台 | 時間軸、泳道、混合區塊、篩選、逐字稿、輪詢、手機 | T-001–T-010、T-035 |
| M5 管理 | Nginx basic auth、內網限制、頻道、編輯、重試、保留、audit、匯入紀錄頁 | T-021–T-031、T-044 |
| M6 生命週期與維運 | 清除排程、磁碟告警、journald 日誌、README 手動部署／更新步驟 | T-028、T-032；T-001–T-032、T-035–T-045 全通過 |
| M7（後期可選） | 打包（Compose）、backup/restore/upgrade 腳本、NAS 備份、乾淨 VM 重複部署演練 | T-033、T-034；新 VM 30 分鐘內完成 |

### 14.1 建議開發策略（Bruce 尚未決定，尚未下達開發指示）

兩種範圍供 Bruce 選擇；選定並下達開發指示前不開始寫程式。

**（A）完整版**：M0–M6 全部，涵蓋 F-001–F-017、F-019；驗收 T-001–T-032、T-035–T-045。M7（打包／NAS 備份）仍屬後續階段。相對工作量：**大**（以 B 為 1，約 2.5–3 倍）。

**（B）最小版本**：匯入＋轉錄＋單頻道時間軸＋句子點擊播放。

| 項目 | 內容 |
|---|---|
| 功能 ID | F-007、F-008、F-009（僅自動重試）、F-005、F-006、F-002（簡化為單頻道泳道）、F-001（預設最近 6 小時） |
| 頻道 | 以設定檔或 seed migration 預建 1 個頻道：channel_key=`145mhz`、name=「緊急頻道」、frequency_mhz=145（P-06，2026-11-04 Bruce 確認），不做頻道 CRUD 後台 |
| 里程碑子集 | M0（全）、M1（全）、M2（全，手動重試改 CLI／DB 操作）、M3（`GET /api/recordings`、逐字稿、音訊 Range 串流）、M4 子集（單泳道、逐字稿卡片、點句播放；不含縮放／混合合併區塊、多頻道篩選、輪詢、手機） |
| 測試子集 | T-001、T-002、T-008、T-010、T-012、T-013–T-020、T-036–T-040、T-042、T-043、T-045 |
| 不含（延至後續） | F-003、F-004、F-010–F-017、F-019（管理後台、保留清除、audit、管理驗證、監控、手機）；因無 admin，管理端點不開放 |
| 相對工作量 | **中**（基準 1） |

差異重點：B 先驗證「匯入→轉錄→播放」主流程與 faster-whisper 在 VM 上的品質／速度；A 一次交付多頻道、管理後台、保留清除與監控。B 完成後可依序補 M4 其餘、M5、M6 升級為 A，資料表與 API 不需重做（M1 已建全表）。

## 變更紀錄

- 0.4.1（2026-11-04）：P-05 重試語意（第 3 次失敗即 failed，間隔僅用 1／5 分鐘，9 章）；P-06 B 版預建頻道 `145mhz`／緊急頻道／145 MHz（14.1）。
- 0.4：Q-05/06/08/10/11/13/14/15/16、R-01/R-02 定案；移除「建議」標示；新增 14.1 建議開發策略（A 完整版／B 最小版本，待 Bruce 決定）；狀態改定稿。
- 0.3：轉錄／驗證／保留 14 天定案；匯入改 `/audio/YYYY/MM/DD/{channel_key}_{YYYYMMDD}_{HHMMSS}.mp3`（建議待確認 Q-05），補解析與錯誤規則；部署改 VM＋systemd，打包與 NAS 備份移至 11.2 後續階段；F-018 降為 P2；新增 T-036–T-045；M7 改為後期可選。
- 0.2：補完資料表、狀態機、完整 API、匯入／轉錄／排程規格、部署打包、前端細節、測試 T-001–T-035、里程碑。
- 0.1：初始草案。
