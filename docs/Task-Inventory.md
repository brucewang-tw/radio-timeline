# Task Inventory｜radio-timeline（B 最小版本＋A 完整版）

- 文件版本：0.2
- 日期：2026-11-04
- 依據：PRD 0.5、SDD 0.4、Spec 0.4（第 14.1 節 B 範圍）、待確認事項.md
- 範圍：F-001、F-002（單頻道）、F-005、F-006、F-007、F-008、F-009（只做自動重試）；M0、M1、M2、M3（公開 API 子集）、M4（單泳道、逐字稿、點句播放）
- 驗收測試子集：T-001、T-002、T-008、T-010、T-012、T-013–T-020、T-036–T-040、T-042、T-043、T-045
- 不含：管理後台與 `/api/admin/*`、保留清除（F-011、F-014）、audit（F-013）、管理驗證（F-016）、監控與磁碟告警（F-017，例外見 TK-04）、縮放（F-003）、篩選（F-004）、輪詢（F-015）、手機（F-019）、打包與 NAS 備份（F-018）
- 結構：TK-01–TK-25 為 B+A（B 先做，A 也需要）；TK-26–TK-42 為 A-only（B 驗收後、Bruce 選 A 才做）。每個 Task 有「範圍」與「前置 Task」欄。
- A 範圍：M0–M6，F-001–F-017、F-019；驗收 T-001–T-032、T-035–T-045。M7 不在本清單。
- 狀態：等 Bruce 說「開始開發」才執行

## 0. 使用規則

1. **每輪只做一個 Task**，照建議順序執行。前置 Task 驗收通過前，不得開始下一個。
2. **驗收通過才往下**：每條驗收方式都要實際執行，並附上指令與輸出。任何一條不通過，該 Task 就是「未完成」。
3. **回報用統一格式**（見第 1 節），每個 Task 都一樣。
4. **不得擴大 scope**：Non-scope 和「不可碰」的內容一律不做。發現需要時，寫在回報的「發現的問題」，不要自行處理。
5. **遇到衝突就停下回報**：文件矛盾、規格不明、前置產物缺漏，或必須修改不可碰範圍時，停止實作，回報後等 Bruce 決定。不得自行修改 PRD／SDD／Spec。
6. 以 Spec 為實作準則。Spec 與 PRD 第 11 章衝突時以 PRD 第 11 章為準，並在回報中列出。
7. 每個 Task 完成時要 commit 到 `brucewang-tw/radio-timeline`，一個 Task 對應一個分支或一組 commit，commit 訊息開頭寫 Task 編號（例如 `TK-05: ...`）。

## 1. 統一完成回報格式

```text
## 完成回報｜{Task 編號} {任務名稱}
- 狀態：完成／未完成／阻塞
- 變更檔案：{路徑清單}
- Commit：{hash 或分支}
- 驗收結果：
  - {驗收項 / Spec 測試 ID}：通過／失敗｜{執行的指令}｜{關鍵輸出}
- 未做（依 Non-scope）：{清單，沒有就寫「無」}
- 發現的問題／文件衝突：{清單，沒有就寫「無」}
- 交接給下一個 Task：{下一個 Task 編號}｜{產物：檔案、指令、設定、資料}
```

## 2. 相依關係

```mermaid
graph TD
  K01[TK-01 倉庫骨架] --> K02[TK-02 VM 環境]
  K01 --> K03[TK-03 DB schema/migration]
  K02 --> K04[TK-04 API 骨架+health+systemd]
  K03 --> K04
  K03 --> K05[TK-05 頻道 seed]
  K05 --> K06[TK-06 檔名解析器]
  K06 --> K07[TK-07 掃描與過濾]
  K07 --> K08[TK-08 去重與衝突]
  K08 --> K09[TK-09 ffprobe/儲存/寫入]
  K09 --> K10[TK-10 import_jobs 與匯入排程]
  K03 --> K11[TK-11 轉錄引擎介面]
  K11 --> K12[TK-12 切句/時間戳/OpenCC]
  K10 --> K13[TK-13 轉錄 worker 狀態機]
  K12 --> K13
  K13 --> K14[TK-14 自動重試與逾時]
  K14 --> K15[TK-15 手動重試 CLI]
  K04 --> K16[TK-16 API channels/recordings]
  K13 --> K16
  K16 --> K17[TK-17 API transcription]
  K16 --> K18[TK-18 API audio Range]
  K01 --> K19[TK-19 前端骨架]
  K17 --> K20[TK-20 單泳道時間軸]
  K19 --> K20
  K20 --> K21[TK-21 逐字稿卡片]
  K18 --> K22[TK-22 點句播放]
  K21 --> K22
  K22 --> K23[TK-23 Nginx+systemd 全服務]
  K15 --> K23
  K23 --> K24[TK-24 端到端驗收]
  K24 --> K25[TK-25 VM 部署驗證+README]
  K25 --> K26[TK-26 多頻道固定泳道]
  K26 --> K27[TK-27 混合式群組區塊]
  K27 --> K28[TK-28 縮放與區間選取]
  K28 --> K29[TK-29 日期與頻道篩選]
  K29 --> K30[TK-30 前台輪詢更新]
  K30 --> K31[TK-31 手機基本支援]
  K25 --> K32[TK-32 管理端存取控制（Nginx）]
  K32 --> K33[TK-33 audit log 寫入與查詢 API]
  K33 --> K34[TK-34 頻道 CRUD API]
  K33 --> K35[TK-35 轉錄手動重試與文字編輯 API]
  K33 --> K36[TK-36 保留天數設定 API]
  K33 --> K37[TK-37 匯入紀錄 API]
  K34 --> K38[TK-38 管理介面 /admin]
  K35 --> K38[TK-38 管理介面 /admin]
  K36 --> K38[TK-38 管理介面 /admin]
  K37 --> K38[TK-38 管理介面 /admin]
  K36 --> K39[TK-39 音訊清除排程]
  K39 --> K40[TK-40 音訊過期提示（前台）]
  K25 --> K41[TK-41 完整監控]
  K31 --> K42[TK-42 A 版端到端驗收與 README 更新]
  K38 --> K42[TK-42 A 版端到端驗收與 README 更新]
  K40 --> K42[TK-42 A 版端到端驗收與 README 更新]
  K41 --> K42[TK-42 A 版端到端驗收與 README 更新]
```

## 3. 建議順序

第 1–25 項是 B（Bruce 目前傾向），先做；第 26–42 項是 A-only，Bruce 選 A 後接著做。

| 順序 | Task | 名稱 | 里程碑 | 前置 | 範圍 |
|---|---|---|---|---|---|
| 1 | TK-01 | 倉庫與專案骨架 | M0 | 無 | B+A |
| 2 | TK-02 | Proxmox VM 基礎環境 | M0 | TK-01 | B+A |
| 3 | TK-03 | DB schema 與 migration | M1 | TK-01 | B+A |
| 4 | TK-04 | API 骨架、health 與 systemd 骨架 | M0 | TK-02, TK-03 | B+A |
| 5 | TK-05 | 單一頻道預置（seed） | M1 | TK-03 | B+A |
| 6 | TK-06 | 檔名解析器 | M1 | TK-05 | B+A |
| 7 | TK-07 | 目錄掃描與檔案過濾 | M1 | TK-06 | B+A |
| 8 | TK-08 | 去重與時間衝突判斷 | M1 | TK-07 | B+A |
| 9 | TK-09 | 音訊驗證、複製儲存、寫入 recording | M1 | TK-08 | B+A |
| 10 | TK-10 | import_jobs 紀錄與 5 分鐘排程 | M1 | TK-09 | B+A |
| 11 | TK-11 | 轉錄引擎介面與 faster-whisper 實作 | M2 | TK-03 | B+A |
| 12 | TK-12 | 切句、時間戳正規化、轉繁體 | M2 | TK-11 | B+A |
| 13 | TK-13 | 轉錄 worker 與狀態機（含自動公開） | M2 | TK-10, TK-12 | B+A |
| 14 | TK-14 | 自動重試 1/5 分鐘與逾時 | M2 | TK-13 | B+A |
| 15 | TK-15 | 手動重試 CLI | M2 | TK-14 | B+A |
| 16 | TK-16 | 公開 API：channels、recordings | M3 | TK-04, TK-13 | B+A |
| 17 | TK-17 | 公開 API：transcription | M3 | TK-16 | B+A |
| 18 | TK-18 | 公開 API：audio Range 串流 | M3 | TK-16 | B+A |
| 19 | TK-19 | 前端骨架與 API client | M4 | TK-01 | B+A |
| 20 | TK-20 | 單泳道時間軸（最近 6 小時） | M4 | TK-17, TK-19 | B+A |
| 21 | TK-21 | 逐字稿卡片 | M4 | TK-20 | B+A |
| 22 | TK-22 | 點句播放 | M4 | TK-18, TK-21 | B+A |
| 23 | TK-23 | Nginx 與三個 systemd 服務整合 | M0／M4 | TK-15, TK-22 | B+A |
| 24 | TK-24 | 端到端驗收 | 全部 | TK-23 | B+A |
| 25 | TK-25 | VM 部署驗證與 README | M0 | TK-24 | B+A |
| 26 | TK-26 | 多頻道固定泳道 | M4 | TK-25 | A-only |
| 27 | TK-27 | 混合式群組區塊 | M4 | TK-26 | A-only |
| 28 | TK-28 | 縮放與區間選取 | M4 | TK-27 | A-only |
| 29 | TK-29 | 日期與頻道篩選 | M4 | TK-28 | A-only |
| 30 | TK-30 | 前台輪詢更新 | M4 | TK-29 | A-only |
| 31 | TK-31 | 手機基本支援 | M4 | TK-30 | A-only |
| 32 | TK-32 | 管理端存取控制（Nginx） | M5 | TK-25 | A-only |
| 33 | TK-33 | audit log 寫入與查詢 API | M5 | TK-32 | A-only |
| 34 | TK-34 | 頻道 CRUD API | M5 | TK-33 | A-only |
| 35 | TK-35 | 轉錄手動重試與文字編輯 API | M5 | TK-33 | A-only |
| 36 | TK-36 | 保留天數設定 API | M5 | TK-33 | A-only |
| 37 | TK-37 | 匯入紀錄 API | M5 | TK-33 | A-only |
| 38 | TK-38 | 管理介面 /admin | M5 | TK-34, TK-35, TK-36, TK-37 | A-only |
| 39 | TK-39 | 音訊清除排程 | M6 | TK-36 | A-only |
| 40 | TK-40 | 音訊過期提示（前台） | M6 | TK-39 | A-only |
| 41 | TK-41 | 完整監控 | M6 | TK-25 | A-only |
| 42 | TK-42 | A 版端到端驗收與 README 更新 | M6 | TK-31, TK-38, TK-40, TK-41 | A-only |

## 4. Task 明細

### TK-01｜倉庫與專案骨架
- **範圍**：B+A
- **前置 Task**：無
- **任務目標**：在 `brucewang-tw/radio-timeline` 建立 api（FastAPI）、worker、web（Next.js＋TypeScript）的目錄骨架與 lint 設定。
- **Scope**：目錄結構（例如 `api/`、`worker/`、`web/`、`migrations/`、`deploy/`）；Python 與 Node 的依賴宣告；lint 與 format 設定；`.env.example`，鍵名依 Spec 11.1；`.gitignore`。
- **Non-scope**：業務邏輯、DB 表、CI 流程（見「發現的問題」P-01）、Docker、打包。
- **可能影響**：倉庫根目錄、`api/`、`worker/`、`web/`、`.env.example`。
- **不可碰**：`docs/`（PRD／SDD／Spec）、倉庫權限與可見性設定、任何實際密碼或憑證。
- **驗收方式**：`ruff check` 與 `npm run lint` 結束碼為 0；`python -c "import fastapi"` 成功；`npm run build` 能 build 空白頁。
- **完成回報**：依第 1 節格式。
- **下一步**：交接 TK-02、TK-03，產物為目錄結構說明與 `.env.example`。

### TK-02｜Proxmox VM 基礎環境
- **範圍**：B+A
- **前置 Task**：TK-01
- **任務目標**：在測試 VM（Debian 12 或 Ubuntu 24.04）安裝 PostgreSQL、Nginx、ffmpeg、Python、Node.js。
- **Scope**：安裝系統套件；建立 DB 與 DB 使用者；建立 `/etc/radio-timeline/env`、`/audio`、`STORAGE_ROOT`；把安裝步驟寫成文件草稿（`deploy/VM_SETUP.md`）。
- **Non-scope**：Nginx 站台設定（TK-23）、TLS 與網域（Q-11 延後）、NAS 掛載、Docker。
- **可能影響**：VM 系統設定、`deploy/VM_SETUP.md`。
- **不可碰**：Proxmox 主機本身、其他 VM、對外防火牆與路由（首版只開放內網）。
- **驗收方式**：`psql "$DATABASE_URL" -c 'select 1'` 成功；`ffprobe -version`、`node -v`、`python3 --version`、`nginx -v` 都有輸出。
- **完成回報**：依第 1 節格式，附各元件版本。
- **下一步**：交接 TK-04，產物為 VM 位址、`DATABASE_URL` 格式（不含密碼）與目錄路徑。

### TK-04｜API 骨架、health 與 systemd 骨架
- **範圍**：B+A
- **前置 Task**：TK-02, TK-03
- **任務目標**：讓 `radio-api`（uvicorn）以 systemd 開機自啟，並提供 `GET /api/health`。
- **Scope**：FastAPI app、統一錯誤格式（Spec 3）、時間一律以 UTC ISO 8601 輸出；`/api/health` 回傳 db 狀態（DB 斷線時回 503），這是 T-045 的需求；`radio-api.service` unit 檔。
- **Non-scope**：磁碟 85% 告警與 queue 統計的完整監控（F-017）、`radio-worker` 與 `radio-web` 的 unit 檔（TK-23）。
- **可能影響**：`api/main.py`、`api/errors.py`、`deploy/systemd/radio-api.service`。
- **不可碰**：`/api/admin/*`（B 範圍不開放）。
- **驗收方式**：`curl -i localhost:8000/api/health` 回 200；停掉 PostgreSQL 後回 503；`systemctl is-enabled radio-api` 顯示 enabled；重開機後仍回 200（T-045 前半）。
- **完成回報**：依第 1 節格式。
- **下一步**：交接 TK-16，產物為 app 結構與錯誤處理工具。

### TK-03｜DB schema 與 migration
- **範圍**：B+A
- **前置 Task**：TK-01
- **任務目標**：依 Spec 第 4 章建立全部資料表（M1 為全表），之後升級 A 版不需重做。
- **Scope**：migration 工具（例如 Alembic）；channels、recordings、transcriptions、transcription_segments、import_jobs、settings、audit_log 的欄位、索引與唯一約束全部照 Spec；settings 初始值 `audio_retention_days=14`。
- **Non-scope**：使用 audit_log 與 settings 的程式邏輯、頻道資料（TK-05）。
- **可能影響**：`migrations/`、`api/models.py`（或共用 `common/db`）。
- **不可碰**：Spec 未定義的欄位、修改 Spec 定義的型別或約束。
- **驗收方式**：在空資料庫跑 `alembic upgrade head` 成功，`downgrade base` 後再 `upgrade` 也成功；`\d recordings` 可看到 `UNIQUE(channel_id, started_at)` 與 `UNIQUE(content_hash)`；`select value from settings where key='audio_retention_days'` 結果為 14。
- **完成回報**：依第 1 節格式，附 `\dt` 輸出。
- **下一步**：交接 TK-05、TK-11，產物為 ORM 模型與 migration 指令。

### TK-05｜單一頻道預置（seed）
- **範圍**：B+A
- **前置 Task**：TK-03
- **任務目標**：用設定檔或 seed migration 預建 1 個頻道（14.1：不做頻道 CRUD）。
- **Scope**：seed 的 channel_key=`145mhz`、name=「緊急頻道」、frequency_mhz=145、sort_order=1、is_active=true；可重複執行，不產生重複資料。
- **Non-scope**：頻道 CRUD API 或 UI、多頻道。
- **可能影響**：`migrations/` 或 `deploy/seed_channel.*`、設定檔。
- **不可碰**：`/api/admin/channels`。
- **驗收方式**：`select channel_key, is_active from channels` 只有 1 筆；seed 連跑兩次仍只有 1 筆。
- **完成回報**：依第 1 節格式，寫明使用的 channel_key（`145mhz`，P-06 已解決）。
- **下一步**：交接 TK-06，產物為 channel_key。

### TK-06｜檔名解析器（`ymd_channel_time`）
- **範圍**：B+A
- **前置 Task**：TK-05
- **任務目標**：把檔案路徑解析成 channel_key、started_at（UTC），或對應的錯誤碼。
- **Scope**：正則 `^([A-Za-z0-9]{1,32})_(\d{8})_(\d{6})\.mp3$`，不分大小寫；channel_key 轉小寫；以 Asia/Taipei 時間轉 UTC；`BAD_FILENAME`、`INVALID_TIMESTAMP`、`DIR_DATE_MISMATCH`（警告）；parser 以 `source_type` 註冊，方便日後擴充。
- **Non-scope**：讀寫檔案系統與 DB、RTLSDR-Airband parser。
- **可能影響**：`worker/importer/parser.py`、對應單元測試。
- **不可碰**：Spec 6.1 的命名格式。
- **驗收方式**：`pytest worker/tests/test_parser.py` 涵蓋 T-036（`twr_20261104_093015.mp3` 解析為 `2026-11-04T01:30:15Z`）、T-038、T-039、T-040（parser 部分）、T-042。
- **完成回報**：依第 1 節格式。
- **下一步**：交接 TK-07，產物為 `parse(path) -> ParsedFile | ParseError` 介面。

### TK-07｜目錄掃描與檔案過濾
- **範圍**：B+A
- **前置 Task**：TK-06
- **任務目標**：遞迴掃描 `IMPORT_ROOTS`，產出候選檔案清單。
- **Scope**：只處理 `*.mp3`；`.tmp`、`.part` 與其他副檔名直接忽略，不記錯誤；mtime 距今不到 60 秒的檔案本輪跳過；以 `(source_path, file_size, file_mtime)` 快速判斷是否已匯入並 skip；查詢頻道，不存在時記 `UNKNOWN_CHANNEL`，停用時記 `CHANNEL_INACTIVE`。
- **Non-scope**：hash 計算、寫入 DB、排程。
- **可能影響**：`worker/importer/scanner.py`、測試。
- **不可碰**：原始檔案。只讀，不得改名、刪除或移動。
- **驗收方式**：以 pytest 在 tmp 目錄驗證 T-016、T-017、T-037（忽略不記錯誤的部分）。
- **完成回報**：依第 1 節格式。
- **下一步**：交接 TK-08，產物為候選檔案清單結構。

### TK-08｜去重與時間衝突判斷
- **範圍**：B+A
- **前置 Task**：TK-07
- **任務目標**：用 SHA-256 判斷內容重複，並偵測同一時間的衝突。
- **Scope**：計算 `content_hash`；hash 已存在時 skip，若路徑不同則更新 source_path（T-015）；同頻道同 started_at 但內容不同時記 `DUPLICATE_TIMESTAMP`，不匯入（R-02）；同一路徑同一 reason 每輪只記一筆。
- **Non-scope**：管理者處理衝突的介面。
- **可能影響**：`worker/importer/dedupe.py`、測試。
- **不可碰**：已存在 recording 的 storage 檔案內容。
- **驗收方式**：pytest 驗證 T-014、T-015、T-043。
- **完成回報**：依第 1 節格式。
- **下一步**：交接 TK-09，產物為判斷結果（new／skip／update_path／error）。

### TK-09｜音訊驗證、複製儲存、寫入 recording
- **範圍**：B+A
- **前置 Task**：TK-08
- **任務目標**：對新檔案執行 ffprobe、複製到內部儲存，並寫入 recording 與 transcription。
- **Scope**：ffprobe 取得 duration，失敗或為 0 時記 `INVALID_AUDIO`；IO 錯誤記 `IO_ERROR`；複製到 `{STORAGE_ROOT}/{channel_id}/YYYY/MM/DD/{recording_id}.mp3`，日期以台北時間計；原始檔保留；在同一個交易中寫入 recording（status=imported，ended_at=started_at+duration）與 transcription（status=pending）。
- **Non-scope**：轉錄、清除音訊。
- **可能影響**：`worker/importer/ingest.py`、測試。
- **不可碰**：刪除或修改原始檔（Q-15）。
- **驗收方式**：pytest 驗證 T-013（單次匯入）、T-018（損壞 MP3）；匯入後 storage 檔案存在、原始檔仍在；DB 中 recording 與 transcription 各 1 筆。
- **完成回報**：依第 1 節格式。
- **下一步**：交接 TK-10，產物為 `import_one(file)`。

### TK-10｜import_jobs 紀錄與 5 分鐘排程
- **範圍**：B+A
- **前置 Task**：TK-09
- **任務目標**：把 TK-07 到 TK-09 串成一次匯入工作，並每 5 分鐘以 APScheduler 執行。
- **Scope**：import_jobs 的 running、succeeded、partial、failed 狀態；計數欄位；errors 最多 200 筆，警告不會讓狀態變成 partial；已有 running 時本輪跳過；掛載點不存在時記為 failed；提供 CLI 手動觸發一次（例如 `python -m worker import-once`）。
- **Non-scope**：`GET` 與 `POST /api/admin/import-jobs`（B 不開放管理端點）、匯入紀錄頁。
- **可能影響**：`worker/importer/job.py`、`worker/scheduler.py`、`worker/__main__.py`。
- **不可碰**：`/api/admin/*`。
- **驗收方式**：整合測試驗證 T-013（放入新檔，下一輪匯入）、T-014（重掃 skip）、T-037（`.part` 改名為 `.mp3` 後下一輪匯入）、T-040（job 有 `DIR_DATE_MISMATCH` 但狀態為 succeeded）；兩個 job 不會同時 running。
- **完成回報**：依第 1 節格式，附一次 job 的 DB 紀錄。
- **下一步**：交接 TK-13，產物為匯入完成後的 pending transcription。

### TK-11｜轉錄引擎介面與 faster-whisper 實作
- **範圍**：B+A
- **前置 Task**：TK-03
- **任務目標**：定義引擎抽象介面，並用 faster-whisper（small、CPU、int8、`language=zh`）實作。
- **Scope**：`TRANSCRIBE_ENGINE` 與 `TRANSCRIBE_MODEL` 設定；回傳原始 segment 與 word 時間戳；空白結果處理。
- **Non-scope**：雲端 API 實作（只保留介面）、切句（TK-12）、DB 操作。
- **可能影響**：`worker/transcribe/engine.py`、`worker/transcribe/faster_whisper_engine.py`。
- **不可碰**：把音訊傳到外部服務。
- **驗收方式**：用樣本 MP3 執行 `python -m worker transcribe-sample <file>`，能輸出中文 segments；記錄 VM 上的轉錄耗時，作為品質與速度的觀察資料。
- **完成回報**：依第 1 節格式，附樣本輸出與耗時。
- **下一步**：交接 TK-12，產物為原始 segments 結構。

### TK-12｜切句、時間戳正規化、轉繁體
- **範圍**：B+A
- **前置 Task**：TK-11
- **任務目標**：把原始 segments 轉成符合 Spec 8 的句子。
- **Scope**：遇到句末標點（。！？）切句；停頓超過 400ms 切句；單句超過 12 秒強制切段；時間戳為整數毫秒，且 `0 ≤ start_ms < end_ms ≤ duration_ms`；相鄰句子重疊時以前一句的 end 截斷；用 OpenCC s2twp 轉繁體；重組 full_text。
- **Non-scope**：DB 寫入、人工編輯。
- **可能影響**：`worker/transcribe/segmenter.py`、測試。
- **不可碰**：引擎介面的定義（TK-11 產物）。
- **驗收方式**：pytest 用假資料覆蓋各種切句規則、時間戳不變式與繁體轉換。
- **完成回報**：依第 1 節格式。
- **下一步**：交接 TK-13，產物為 `segment(raw, duration_ms)`。

### TK-13｜轉錄 worker 與狀態機（含自動公開 F-007）
- **範圍**：B+A
- **前置 Task**：TK-10, TK-12
- **任務目標**：常駐 worker 每 10 秒處理 pending 項目，成功即 completed（自動公開）。
- **Scope**：pending → processing → completed；並行數 1（可設定）；寫入 full_text、segments、engine、language、completed_at；recording 狀態改為 ready；音訊無法讀取時把 recording 標為 error；空白結果為 completed，full_text 為空字串，segments 為空陣列。
- **Non-scope**：重試（TK-14）、人工編輯、管理端 API。
- **可能影響**：`worker/transcribe/worker.py`、`worker/scheduler.py`。
- **不可碰**：匯入模組的行為（TK-06 到 TK-10）。
- **驗收方式**：整合測試時用 mock 引擎，放入檔案後 transcription 變成 completed、segments 有寫入；T-008 的資料面為未完成時 status 不是 completed。
- **完成回報**：依第 1 節格式。
- **下一步**：交接 TK-14、TK-16，產物為 completed 資料。

### TK-14｜自動重試 1／5 分鐘與逾時
- **範圍**：B+A
- **前置 Task**：TK-13
- **任務目標**：失敗時自動重試，最多 3 次。
- **Scope**：processing 失敗後，retry_count 加 1，記錄 last_error；retry_count 小於 3 時進入 retry_wait 並設定 next_retry_at（第 1 次失敗 1 分鐘、第 2 次失敗 5 分鐘），到期後回到 pending；達 3 次時改為 failed；單檔逾時為音長的 5 倍，至少 120 秒，逾時視為失敗。
- **Non-scope**：手動重試 API（T-021、T-022）。
- **可能影響**：`worker/transcribe/worker.py`、`worker/transcribe/retry.py`、測試。
- **不可碰**：Spec 5.2 的狀態機定義。
- **驗收方式**：用 mock 引擎強制失敗並凍結時間，驗證 T-019（retry_wait，1 分鐘後重試）與 T-020（連續 3 次失敗後為 failed）。
- **完成回報**：依第 1 節格式。第 3 次失敗即 failed（P-05 已解決）。
- **下一步**：交接 TK-15。

### TK-15｜手動重試 CLI
- **範圍**：B+A
- **前置 Task**：TK-14
- **任務目標**：依 14.1「手動重試改用 CLI 或 DB 操作」，提供命令列重試。
- **Scope**：`python -m worker retry <transcription_id>`；適用於 failed 或 completed 的項目，執行後重置為 pending 並把 retry_count 歸零；processing 中拒絕執行，結束碼不為 0；completed 項目需要 `--force` 確認，因為會覆寫結果。
- **Non-scope**：`/api/admin/transcriptions/{id}/retry`、audit 紀錄、UI。
- **可能影響**：`worker/__main__.py`、`worker/cli.py`。
- **不可碰**：`/api/admin/*`。
- **驗收方式**：對 failed 項目執行 CLI 後變成 pending 且 retry_count=0；對 processing 項目執行時被拒絕。
- **完成回報**：依第 1 節格式。
- **下一步**：交接 TK-23，產物為 CLI 用法，寫入 README 草稿。

### TK-16｜公開 API：channels、recordings
- **範圍**：B+A
- **前置 Task**：TK-04, TK-13
- **任務目標**：實作 `GET /api/channels` 與 `GET /api/recordings`。
- **Scope**：channels 只回傳 is_active 頻道；recordings 的 from／to 預設為 now-6h／now，跨度超過 7 天回 400，參數錯誤回 400；接受 channel_ids；回傳 preview；has_transcription 只在 completed 時為 true；未完成的錄音也要回傳。
- **Non-scope**：前端篩選 UI、輪詢。
- **可能影響**：`api/routes/public.py`、`api/schemas.py`、測試。
- **不可碰**：回傳未 completed 的逐字稿內容。
- **驗收方式**：API 合約測試（pytest＋httpx）：預設區間為 6 小時（T-002 的資料面）、未完成項目 has_transcription=false（T-008 的資料面）、跨度 8 天回 400。
- **完成回報**：依第 1 節格式。
- **下一步**：交接 TK-17、TK-18、TK-20，產物為回應範例。

### TK-17｜公開 API：transcription
- **範圍**：B+A
- **前置 Task**：TK-16
- **任務目標**：實作 `GET /api/recordings/{id}/transcription`。
- **Scope**：只回傳 completed 的逐字稿；不存在或未完成時回 404；segments 依 sequence 排序。
- **Non-scope**：編輯端點。
- **可能影響**：`api/routes/public.py`、測試。
- **不可碰**：`PATCH` 相關端點。
- **驗收方式**：合約測試：completed 回 200，結構符合 Spec 7.1；pending 回 404；不存在的 id 回 404。
- **完成回報**：依第 1 節格式。
- **下一步**：交接 TK-20、TK-21。

### TK-18｜公開 API：audio Range 串流
- **範圍**：B+A
- **前置 Task**：TK-16
- **任務目標**：實作 `GET /api/recordings/{id}/audio`。
- **Scope**：支援 200 與 206 Range 回應；`Content-Type: audio/mpeg`、`Content-Disposition: inline`、`Accept-Ranges: bytes`；Range 錯誤回 416；不存在回 404；`audio_present=false` 時回 410（B 不做清除，此情況只是預留，見 P-04）。
- **Non-scope**：下載端點、目錄列表。
- **可能影響**：`api/routes/audio.py`、測試。
- **不可碰**：任何 `attachment` 下載行為。
- **驗收方式**：`curl -I` 檢查標頭（T-012 的 API 面）；`curl -H 'Range: bytes=0-99'` 回 206 且內容 100 bytes；不合法 Range 回 416。
- **完成回報**：依第 1 節格式。
- **下一步**：交接 TK-22。

### TK-19｜前端骨架與 API client
- **範圍**：B+A
- **前置 Task**：TK-01
- **任務目標**：建立 Next.js 公開首頁骨架與型別化的 API client。
- **Scope**：首頁免登入；API client 對應 channels、recordings、transcription、audio URL；顯示時間一律轉 Asia/Taipei。
- **Non-scope**：`/admin` 頁面、日期選擇、頻道多選、手機版型、輪詢。
- **可能影響**：`web/app/page.tsx`、`web/lib/api.ts`、`web/lib/time.ts`。
- **不可碰**：`/admin` 路由。
- **驗收方式**：`npm run build` 成功；`npm run lint` 通過；開首頁不需登入（T-001）。
- **完成回報**：依第 1 節格式。
- **下一步**：交接 TK-20。

### TK-20｜單泳道時間軸（最近 6 小時）
- **範圍**：B+A
- **前置 Task**：TK-17, TK-19
- **任務目標**：用 SVG 或 Canvas 畫出單一頻道泳道，每筆 recording 一個區塊。
- **Scope**：固定顯示最近 6 小時（F-001）；區塊寬度等於時長；狀態樣式分「已轉錄」與「轉錄中」；點擊區塊時選取該 recording。
- **Non-scope**：多泳道、群組合併區塊、縮放與區間選取、篩選、輪詢、「音訊已過期」樣式、手機版型。
- **可能影響**：`web/components/Timeline.tsx`。
- **不可碰**：API 合約（TK-16、TK-17 產物）。
- **驗收方式**：手動或 Playwright 檢查 T-002（首次載入為最近 6 小時）與 T-008（未完成項目顯示「轉錄中」，沒有逐字稿）。
- **完成回報**：依第 1 節格式，附截圖。
- **下一步**：交接 TK-21，產物為選取事件。

### TK-21｜逐字稿卡片
- **範圍**：B+A
- **前置 Task**：TK-20
- **任務目標**：選取 recording 後顯示完整逐字稿卡片（F-005）。
- **Scope**：句子是可點元素，滑鼠移上時高亮；空白結果顯示「無可辨識語音」；未完成時不顯示逐字稿。
- **Non-scope**：編輯、搜尋（T-007：不得出現搜尋）。
- **可能影響**：`web/components/TranscriptCard.tsx`。
- **不可碰**：時間軸元件的介面。
- **驗收方式**：Playwright：點區塊後卡片顯示 segments；空白結果顯示指定文字；頁面上沒有搜尋框。
- **完成回報**：依第 1 節格式。
- **下一步**：交接 TK-22，產物為句子點擊事件（start_ms、end_ms）。

### TK-22｜點句播放
- **範圍**：B+A
- **前置 Task**：TK-18, TK-21
- **任務目標**：點擊句子時從 start_ms 播放，播到 end_ms 停止（F-006、Q-13）。
- **Scope**：使用 HTML5 Audio 與 Range；播放中句子高亮；`controlsList="nodownload"`；畫面上沒有下載按鈕。
- **Non-scope**：自動接續下一句、410 過期提示 UI（T-011 不在 B 範圍）。
- **可能影響**：`web/components/Player.tsx`、`TranscriptCard.tsx`。
- **不可碰**：audio API 的標頭行為。
- **驗收方式**：Playwright 或手動驗證 T-010（currentTime 從 start_ms 開始，到 end_ms 停止）、T-012（沒有下載入口）。
- **完成回報**：依第 1 節格式，附錄影或截圖說明。
- **下一步**：交接 TK-23。

### TK-23｜Nginx 與三個 systemd 服務整合
- **範圍**：B+A
- **前置 Task**：TK-15, TK-22
- **任務目標**：在 VM 上以 systemd 執行 `radio-api`、`radio-worker`、`radio-web`，並由 Nginx 反向代理公開路徑。
- **Scope**：三個 unit 檔，皆開機自啟、失敗時重啟；日誌寫入 journald；Nginx 代理 `/` 與 `/api/`；關閉目錄列表；`/admin` 與 `/api/admin/` 一律拒絕存取（B 不開放）。
- **Non-scope**：basic auth 與 htpasswd、ADMIN_ALLOW_CIDRS 規則（F-016）、TLS、Docker。
- **可能影響**：`deploy/systemd/*.service`、`deploy/nginx/radio-timeline.conf`。
- **不可碰**：VM 以外的網路設定、對外開放的連接埠（首版只限內網）。
- **驗收方式**：`systemctl status radio-{api,worker,web}` 皆為 active；透過 Nginx 執行 `curl /api/health` 回 200；`curl /api/admin/x` 不會回到 API。
- **完成回報**：依第 1 節格式。
- **下一步**：交接 TK-24，產物為 VM 存取網址。

### TK-24｜端到端驗收
- **範圍**：B+A
- **前置 Task**：TK-23
- **任務目標**：在 VM 上以真實樣本跑完整流程：放入 MP3、匯入、轉錄、時間軸、逐字稿、點句播放。
- **Scope**：逐項執行 B 範圍測試子集：T-001、T-002、T-008、T-010、T-012、T-013–T-020、T-036–T-040、T-042、T-043；修正過程中發現的缺陷，只能修在各 Task 原本的範圍內。
- **Non-scope**：新功能、A 版項目。
- **可能影響**：`tests/e2e/`、缺陷修正涉及的檔案。
- **不可碰**：Spec 的預期結果。測試不通過時要修程式，不得改預期結果。
- **驗收方式**：產出一張驗收表，列出每個測試 ID 的結果與證據（指令輸出或截圖），全部通過；另附 faster-whisper small 的品質與速度觀察。
- **完成回報**：依第 1 節格式，附驗收表。
- **下一步**：交接 TK-25。

### TK-25｜VM 部署驗證與 README
- **範圍**：B+A
- **前置 Task**：TK-24
- **任務目標**：確認重開機後服務自動啟動，並寫出手動部署與更新步驟。
- **Scope**：重開 VM 後檢查 T-045；README 寫明安裝（引用 `VM_SETUP.md`）、設定、`git pull`、migration、`systemctl restart` 的更新流程、CLI 重試與匯入指令、磁碟估算（14 天約 70GB，建議預留 150GB 以上）。
- **Non-scope**：install、upgrade、backup、restore 腳本、Compose、NAS 備份（M7）。
- **可能影響**：`README.md`、`deploy/VM_SETUP.md`。
- **不可碰**：`docs/` 中的 PRD／SDD／Spec。
- **驗收方式**：`sudo reboot` 後三個服務都是 active，`curl /api/health` 回 200（T-045）；另一位執行者照 README 能完成一次更新流程。
- **完成回報**：依第 1 節格式。
- **下一步**：B 版完成。若 Bruce 選 A，接著做 TK-26。回報 Bruce，由他決定是否進入 A 版（M4 其餘、M5、M6）。

## 4b. A-only Task 明細

### TK-26｜多頻道固定泳道
- **範圍**：A-only（M4）
- **前置 Task**：TK-25
- **任務目標**：F-002：依 sort_order 顯示多條泳道（只顯示 is_active）
- **Scope**：泳道排序與標籤、多頻道資料查詢
- **Non-scope**：群組區塊、篩選；其他 A-only Task 的內容。
- **可能影響**：web/components/Timeline.tsx
- **不可碰**：API 合約；docs/ 的 PRD／SDD／Spec。
- **驗收方式**：T-003；pytest 或 Playwright 結果，以及 lint 通過。
- **完成回報**：依第 1 節格式。
- **下一步**：TK-27，交接本 Task 新增的端點、元件或設定。

### TK-27｜混合式群組區塊
- **範圍**：A-only（M4）
- **前置 Task**：TK-26
- **任務目標**：F-002：相鄰間隔 < N 像素時合併為群組並顯示數量；點擊後放大或列出清單
- **Scope**：合併演算法、群組 UI、「音訊已過期」樣式
- **Non-scope**：縮放控制；其他 A-only Task 的內容。
- **可能影響**：web/components/Timeline.tsx、web/lib/grouping.ts
- **不可碰**：單筆區塊的選取事件；docs/ 的 PRD／SDD／Spec。
- **驗收方式**：T-004（放大後展開的部分在 TK-28 補驗）；pytest 或 Playwright 結果，以及 lint 通過。
- **完成回報**：依第 1 節格式。
- **下一步**：TK-28，交接本 Task 新增的端點、元件或設定。

### TK-28｜縮放與區間選取
- **範圍**：A-only（M4）
- **前置 Task**：TK-27
- **任務目標**：F-003：滾輪與按鈕縮放 15 分鐘～24 小時；拖曳選取區間後重新查詢
- **Scope**：縮放狀態、區間查詢、跨度 7 天限制提示
- **Non-scope**：日期選擇；其他 A-only Task 的內容。
- **可能影響**：web/components/Timeline.tsx、web/lib/viewport.ts
- **不可碰**：API 的 7 天上限；docs/ 的 PRD／SDD／Spec。
- **驗收方式**：T-004、T-005（區間）；pytest 或 Playwright 結果，以及 lint 通過。
- **完成回報**：依第 1 節格式。
- **下一步**：TK-29，交接本 Task 新增的端點、元件或設定。

### TK-29｜日期與頻道篩選
- **範圍**：A-only（M4）
- **前置 Task**：TK-28
- **任務目標**：F-004：日期選擇（預設今天）、「最近 6 小時」快捷、頻道多選；不提供搜尋
- **Scope**：篩選列 UI；轉換為 from／to 與 channel_ids
- **Non-scope**：搜尋功能；其他 A-only Task 的內容。
- **可能影響**：web/components/FilterBar.tsx
- **不可碰**：不得新增搜尋；docs/ 的 PRD／SDD／Spec。
- **驗收方式**：T-005、T-006、T-007；pytest 或 Playwright 結果，以及 lint 通過。
- **完成回報**：依第 1 節格式。
- **下一步**：TK-30，交接本 Task 新增的端點、元件或設定。

### TK-30｜前台輪詢更新
- **範圍**：A-only（M4）
- **前置 Task**：TK-29
- **任務目標**：F-015：每 10 分鐘輪詢，保留篩選、縮放與選取狀態；失敗時顯示「更新失敗」，下次再試
- **Scope**：輪詢 hook、更新時間顯示
- **Non-scope**：SSE／WebSocket；其他 A-only Task 的內容。
- **可能影響**：web/lib/usePolling.ts、web/app/page.tsx
- **不可碰**：—；docs/ 的 PRD／SDD／Spec。
- **驗收方式**：T-009；pytest 或 Playwright 結果，以及 lint 通過。
- **完成回報**：依第 1 節格式。
- **下一步**：TK-31，交接本 Task 新增的端點、元件或設定。

### TK-31｜手機基本支援
- **範圍**：A-only（M4）
- **前置 Task**：TK-30
- **任務目標**：F-019：寬度 < 768px 時泳道垂直捲動、時間軸橫向捲動；逐字稿卡片全寬；可篩選與播放
- **Scope**：RWD 樣式
- **Non-scope**：原生 App；其他 A-only Task 的內容。
- **可能影響**：web/styles、各元件
- **不可碰**：電腦版版面；docs/ 的 PRD／SDD／Spec。
- **驗收方式**：T-035（375px）；pytest 或 Playwright 結果，以及 lint 通過。
- **完成回報**：依第 1 節格式。
- **下一步**：TK-32，交接本 Task 新增的端點、元件或設定。

### TK-32｜管理端存取控制（Nginx）
- **範圍**：A-only（M5）
- **前置 Task**：TK-25
- **任務目標**：F-016：/admin 與 /api/admin/ 只允許 ADMIN_ALLOW_CIDRS，並用 htpasswd basic auth；轉送 X-Remote-User；API 端取得 actor
- **Scope**：Nginx 設定、API 的 actor 依賴、admin router 骨架
- **Non-scope**：應用層帳號表（SDD 4.8 不需要）；其他 A-only Task 的內容。
- **可能影響**：deploy/nginx/*、api/routes/admin/__init__.py
- **不可碰**：實際密碼不得進倉庫；不得改動公開路徑；docs/ 的 PRD／SDD／Spec。
- **驗收方式**：T-029、T-030；pytest 或 Playwright 結果，以及 lint 通過。
- **完成回報**：依第 1 節格式。
- **下一步**：TK-33，交接本 Task 新增的端點、元件或設定。

### TK-33｜audit log 寫入與查詢 API
- **範圍**：A-only（M5）
- **前置 Task**：TK-32
- **任務目標**：F-013：共用 audit 寫入函式（summary 只存前後值摘要）；GET /api/admin/audit-logs 支援篩選與分頁（page_size ≤ 200）
- **Scope**：audit 工具、查詢端點
- **Non-scope**：UI（TK-38）；其他 A-only Task 的內容。
- **可能影響**：api/audit.py、api/routes/admin/audit.py
- **不可碰**：不得記錄全文 diff 歷程；docs/ 的 PRD／SDD／Spec。
- **驗收方式**：T-031；pytest 或 Playwright 結果，以及 lint 通過。
- **完成回報**：依第 1 節格式。
- **下一步**：TK-34，交接本 Task 新增的端點、元件或設定。

### TK-34｜頻道 CRUD API
- **範圍**：A-only（M5）
- **前置 Task**：TK-33
- **任務目標**：F-010：GET、POST、PATCH、DELETE /api/admin/channels；key 重複回 409；有錄音時禁止刪除，回 409；每項操作寫 audit
- **Scope**：頻道端點；匯入在頻道新增或啟用後的下一輪自動匯入
- **Non-scope**：UI；其他 A-only Task 的內容。
- **可能影響**：api/routes/admin/channels.py
- **不可碰**：TK-05 的 seed 資料行為；docs/ 的 PRD／SDD／Spec。
- **驗收方式**：T-025、T-026、T-041；pytest 或 Playwright 結果，以及 lint 通過。
- **完成回報**：依第 1 節格式。
- **下一步**：TK-35，交接本 Task 新增的端點、元件或設定。

### TK-35｜轉錄手動重試與文字編輯 API
- **範圍**：A-only（M5）
- **前置 Task**：TK-33
- **任務目標**：F-009（手動）、F-012：POST retry（processing 中回 409）；PATCH segments 重組 full_text、設定 edited_at、空字串回 400；PATCH transcription 只在沒有 segments 時可用；每項操作寫 audit；不留歷程
- **Scope**：重試與編輯端點
- **Non-scope**：歷程表；其他 A-only Task 的內容。
- **可能影響**：api/routes/admin/transcriptions.py
- **不可碰**：Spec 5.2 狀態機；時間戳不可修改；docs/ 的 PRD／SDD／Spec。
- **驗收方式**：T-021、T-022、T-023、T-024；pytest 或 Playwright 結果，以及 lint 通過。
- **完成回報**：依第 1 節格式。
- **下一步**：TK-36，交接本 Task 新增的端點、元件或設定。

### TK-36｜保留天數設定 API
- **範圍**：A-only（M5）
- **前置 Task**：TK-33
- **任務目標**：F-011：GET、PUT /api/admin/settings/retention，範圍 1–365 的整數，預設 14；寫 audit
- **Scope**：設定端點
- **Non-scope**：清除排程（TK-39）；其他 A-only Task 的內容。
- **可能影響**：api/routes/admin/settings.py
- **不可碰**：settings 表結構；docs/ 的 PRD／SDD／Spec。
- **驗收方式**：T-027、T-044；pytest 或 Playwright 結果，以及 lint 通過。
- **完成回報**：依第 1 節格式。
- **下一步**：TK-37，交接本 Task 新增的端點、元件或設定。

### TK-37｜匯入紀錄 API
- **範圍**：A-only（M5）
- **前置 Task**：TK-33
- **任務目標**：GET、POST /api/admin/import-jobs：列表與手動觸發；已有 running 時回 409；寫 audit
- **Scope**：把 TK-10 的 CLI 觸發包成 API
- **Non-scope**：匯入邏輯本身；其他 A-only Task 的內容。
- **可能影響**：api/routes/admin/import_jobs.py
- **不可碰**：匯入模組（TK-06–TK-10）；docs/ 的 PRD／SDD／Spec。
- **驗收方式**：T-013（手動觸發）；pytest 或 Playwright 結果，以及 lint 通過。
- **完成回報**：依第 1 節格式。
- **下一步**：TK-38，交接本 Task 新增的端點、元件或設定。

### TK-38｜管理介面 /admin
- **範圍**：A-only（M5）
- **前置 Task**：TK-34, TK-35, TK-36, TK-37
- **任務目標**：12.7：頻道、轉錄（failed 與最近項目，可重試、編輯句子；重新轉錄前二次確認）、保留設定（提示調長天數無法救回已清除音訊）、匯入紀錄、操作紀錄頁
- **Scope**：admin 頁面
- **Non-scope**：新增 API；其他 A-only Task 的內容。
- **可能影響**：web/app/admin/*
- **不可碰**：公開頁面；docs/ 的 PRD／SDD／Spec。
- **驗收方式**：T-021–T-031 的 UI 面；pytest 或 Playwright 結果，以及 lint 通過。
- **完成回報**：依第 1 節格式。
- **下一步**：TK-39，交接本 Task 新增的端點、元件或設定。

### TK-39｜音訊清除排程
- **範圍**：A-only（M6）
- **前置 Task**：TK-36
- **任務目標**：F-014：每日 03:00（Asia/Taipei）刪除 started_at < now - retention_days 且 audio_present=true 的音訊；設定 audio_present=false 與 audio_purged_at；保留逐字稿；每輪寫一筆 system audit
- **Scope**：清除工作
- **Non-scope**：NAS 備份清除；其他 A-only Task 的內容。
- **可能影響**：worker/lifecycle/purge.py、worker/scheduler.py
- **不可碰**：原始匯入目錄的檔案（Q-15 規定保留）；docs/ 的 PRD／SDD／Spec。
- **驗收方式**：T-028；pytest 或 Playwright 結果，以及 lint 通過。
- **完成回報**：依第 1 節格式。
- **下一步**：TK-40，交接本 Task 新增的端點、元件或設定。

### TK-40｜音訊過期提示（前台）
- **範圍**：A-only（M6）
- **前置 Task**：TK-39
- **任務目標**：收到 410 時顯示「音訊已過期」，文字照常顯示；時間軸區塊顯示過期樣式
- **Scope**：播放器錯誤處理
- **Non-scope**：—；其他 A-only Task 的內容。
- **可能影響**：web/components/Player.tsx
- **不可碰**：audio API；docs/ 的 PRD／SDD／Spec。
- **驗收方式**：T-011；pytest 或 Playwright 結果，以及 lint 通過。
- **完成回報**：依第 1 節格式。
- **下一步**：TK-41，交接本 Task 新增的端點、元件或設定。

### TK-41｜完整監控
- **範圍**：A-only（M6）
- **前置 Task**：TK-25
- **任務目標**：F-017：health 加入 disk_used_pct（≥ 85% 時回 warn）、queue、last_import_at；每 10 分鐘檢查磁碟，≥ 85% 寫 warn log；日誌集中到 journald
- **Scope**：health 擴充、磁碟檢查排程
- **Non-scope**：Prometheus／Grafana；其他 A-only Task 的內容。
- **可能影響**：api/routes/health.py、worker/monitor.py
- **不可碰**：—；docs/ 的 PRD／SDD／Spec。
- **驗收方式**：T-032；pytest 或 Playwright 結果，以及 lint 通過。
- **完成回報**：依第 1 節格式。
- **下一步**：TK-42，交接本 Task 新增的端點、元件或設定。

### TK-42｜A 版端到端驗收與 README 更新
- **範圍**：A-only（M6）
- **前置 Task**：TK-31, TK-38, TK-40, TK-41
- **任務目標**：執行 T-001–T-032、T-035–T-045 全部測試；README 補上管理端與維運說明
- **Scope**：驗收表、README
- **Non-scope**：M7 打包與備份（T-033、T-034）；其他 A-only Task 的內容。
- **可能影響**：tests/e2e/、README.md
- **不可碰**：Spec 的預期結果；docs/ 的 PRD／SDD／Spec。
- **驗收方式**：T-001–T-032、T-035–T-045 全部通過；pytest 或 Playwright 結果，以及 lint 通過。
- **完成回報**：依第 1 節格式。
- **下一步**：A 版完成，回報 Bruce，交接本 Task 新增的端點、元件或設定。

## 5. 發現的問題（文件矛盾與缺口，未修改 PRD／SDD／Spec）

- **P-01 CI lint**：M0 包含「CI lint」，但文件沒有定義 CI 平台與內容。本清單只做本機 lint（TK-01）。是否要用 GitHub Actions，請 Bruce 決定。
- **P-02 health 與 F-017**：B 範圍排除 F-017（health），但 M0 的驗收是「VM 上 health 200」，T-045 也要求 health 200。本清單在 TK-04 實作最小版 health（只檢查 db），磁碟告警與 queue 統計不做。
- **P-03 M1／M2「全」與「不開放管理端點」互相衝突**：M1 包含「管理匯入 API」，M2 的驗收包含 T-021、T-022（管理重試 API），但 14.1 寫明不開放管理端點，手動重試改用 CLI。本清單以 14.1 為準：匯入改用 CLI 觸發（TK-10），重試改用 CLI（TK-15），T-021 與 T-022 不驗收。
- **P-04 M3 子集的範圍**：14.1 的 M3 只列 recordings、逐字稿、音訊 Range，沒有列 `GET /api/channels` 與 `/api/health`，但前端泳道標籤需要頻道名稱，T-045 也需要 health。本清單兩者都納入。此外 B 不做清除，410 與 T-011 實際上不會觸發，只在 API 預留。
- **P-05 重試次數的語意**（**已解決** 2026-11-04：Bruce 確認第 3 次失敗即 failed；間隔只用 1、5 分鐘，Spec 9 章／SDD 6.2 已更新）：Spec 5.2 寫「retry_count < 3 → retry_wait，達 3 → failed」，間隔有 1、5、15 分鐘三個值。照此規則，第 3 次失敗就直接 failed，15 分鐘的間隔永遠用不到。T-020 寫「連續失敗 3 次 → failed」，與 5.2 一致，但和「自動重試 3 次」（Q-14）可能要失敗 4 次才 failed 的理解不同。請 Bruce 確認。
- **P-06 預置頻道的值沒有定義**（**已解決** 2026-11-04：`145mhz`／緊急頻道／145 MHz）：14.1 只寫「預建 1 個頻道」，沒有給 channel_key、名稱與頻率，`twr`／塔台／118.1 只是 Spec 裡的範例。TK-05 需要 Bruce 提供實際值，否則先用 `twr` 並標示為暫定。
- **P-07 brief 的對應與文件不符**：F-007 在 Spec 中是「轉錄完成自動公開」，不是保留天數設定（保留天數是 F-011，不在 B 範圍）。T-010 是「點句播放」，不是音訊到期提示（到期提示是 T-011，不在 B 範圍）。本清單依文件撰寫，沒有保留天數設定 Task，也沒有到期提示 Task。保留天數只在 TK-03 寫入 settings 初始值 14。
- **P-08 文件版本互相引用不一致**：Spec 0.4 的標頭寫「對應 PRD 0.4、SDD 0.3」，SDD 0.4 寫「對應 PRD 0.4、Spec 0.3」，實際最新版本是 PRD 0.5、SDD 0.4、Spec 0.4。
- **P-09 「同內容不同路徑」要更新哪些欄位**：Spec 6.2 只寫更新 source_path，SDD 5.3 寫「更新 source_path／storage_key 對應」。本清單照 Spec，只更新 source_path。
- **P-10 Nginx 在 B 的角色**：M0 要安裝 Nginx，但 B 不需要管理端驗證。本清單讓 Nginx 只做公開路徑代理，並封鎖 `/admin` 與 `/api/admin/`（TK-23）。這是推論，不是文件明文。
- **P-11 編號與章節順序**：TK-03（DB）排在 TK-04（API 骨架）之前執行，但第 4 節明細中 TK-04 的段落寫在 TK-03 前面。請以「前置 Task」欄與第 3 節順序為準。
- **P-12 A 版 F-009 手動重試**：A 版改用 API（TK-35）後，TK-15 的 CLI 是否保留，文件沒有說明。本清單建議保留，作為維運備用。

## 變更紀錄

- 0.2（2026-11-04）：P-05、P-06 已解決；更新 TK-05、TK-14；Bruce 確認範圍 B 並下達開始。
