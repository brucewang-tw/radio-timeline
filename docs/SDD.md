# SDD｜radio-timeline 系統設計文件

- 文件版本：0.4（定稿）
- 日期：2026-11-04
- 狀態：定稿（待 Bruce 下達開發指示）
- 對應：PRD 0.4、Spec 0.3

## 1. 設計目標與限制

- 公開時間軸＋完整逐字稿＋句子級播放。
- 音訊來源：`/audio/YYYY/MM/DD/{頻道代號}_{YYYYMMDD}_{HHMMSS}.mp3`（Q-05 已確認）掃描匯入；parser 可替換，相容 RTLSDR-Airband 等來源。
- 管理後台僅 VPN／內網：頻道 CRUD、保留天數、文字修改、重試轉錄、audit log。
- 部署：首版直接在 Proxmox VM 以 systemd 執行；打包與 NAS 備份延後（Q-03、Q-09）；基本監控；手動更新。
- 硬體參考環境：迷你主機 AMD Ryzen 5 5500U、32GB RAM、無獨立 GPU（轉錄選型須考量）。

## 2. 技術架構

| 層次 | 方案 | 職責 | 狀態 |
|---|---|---|---|
| 前端 | Next.js + TypeScript | 公開站、時間軸、逐字稿、管理介面 | 定案 |
| 時間軸 | 自製 SVG／Canvas | 固定泳道、混合式區塊、縮放／區間 | 定案 |
| API | FastAPI（Python） | 公開 API、管理 API、串流 | 定案 |
| 資料庫 | PostgreSQL | 中繼資料、逐字稿、設定、audit | 定案 |
| 音訊儲存 | 本機磁碟（可掛 NAS） | MP3 檔案；串流由 API 提供 | 定案 |
| 播放 | HTML5 Audio + HTTP Range | 句子定位播放 | 定案 |
| 匯入／排程 | 背景 worker＋APScheduler | 掃描、轉錄佇列、清除 | 定案 |
| 反向代理 | Nginx | TLS、公開／管理路徑分離、管理端 basic auth | 已確認（Q-04） |
| 轉錄 | faster-whisper 本機 | 見 6.3 | 已確認（Q-02） |
| 部署 | Proxmox VM 上 systemd 服務 | 見第 10 章；打包延後 | 定案（Q-03：首版不打包） |

## 3. 邏輯架構

``` text
錄音端 → /audio/YYYY/MM/DD/*.mp3（本機／NAS）
        │
        ▼
匯入服務（定期掃描、解析、去重、整理）
        │
        ├──► 音訊儲存（依頻道／日期）
        │
        ▼
轉錄工作佇列（自動／手動重試）
        │
        ▼
transcriptions + transcription_segments
        │
        ▼
PostgreSQL
        │
        ├──► 公開 API ──► 公開網站（輪詢更新）
        │                      └──► 音訊串流（Range）
        │
        └──► 管理 API（VPN／內網＋驗證）
```

## 4. 核心資料模型

欄位細節與型別見 Spec 第 4 章。此處僅列實體與責任。

### 4.1 channels

頻道主檔。管理者 CRUD。匯入時依解析規則對應至 channel。

### 4.2 recordings

單段音訊。含來源路徑、去重指紋、起訖時間、儲存位置、狀態、音訊是否仍存在。

### 4.3 transcriptions

對應一筆 recording。狀態機見 Spec。full_text 為目前生效全文（管理者修改直接覆寫，**不保留歷程**）。

### 4.4 transcription_segments

句子／片段：sequence、start_ms、end_ms、text。管理者改文字時一併更新 segment 與 full_text。

### 4.5 import_jobs

每次掃描／匯入工作紀錄：開始結束、掃描路徑、新增／跳過／失敗數。

### 4.6 settings

鍵值設定。至少含 `audio_retention_days`。

### 4.7 audit_log

重要操作紀錄：誰、何時、動作、目標、前後摘要（見 Spec）。**不**記錄逐字稿每次字元變更的完整 diff 歷程；僅記「編輯了某 recording／transcription」一筆事件。

### 4.8 admin_users（不需要）

Q-04 已確認採 Nginx basic auth，不建此表；操作者名稱取自 basic auth 使用者（Nginx 轉送 `X-Remote-User`）。

## 5. 匯入服務

### 5.1 掃描

- 設定一或多個 watch 根目錄（預設 `/audio`，可為 NAS 掛載點）。
- 排程定期掃描（每 **5 分鐘**，Q-15 已確認）。
- 只處理 `.mp3`；`.tmp`／`.part` 等寫入中檔案與其他副檔名一律忽略。

### 5.2 檔案命名與解析（Q-05 已確認）

- 目錄：`/audio/YYYY/MM/DD/`；檔名：`{頻道代號}_{YYYYMMDD}_{HHMMSS}.mp3`，例 `/audio/2026/11/04/twr_20261104_093015.mp3`。
- 時間為台灣時間（UTC+8），匯入時轉 UTC 存 `started_at`。
- 頻道代號：英數字，對應 `channels.channel_key`（不分大小寫，存小寫）；中文顯示名在後台設定。
- 錄音端寫入中用 `.tmp`／`.part`，寫完才改名為 `.mp3`。
- 頻道與時間**以檔名為準**；目錄日期僅作整理用，與檔名不符時記 `DIR_DATE_MISMATCH` 警告但仍匯入（R-01 已確認）。
- 同頻道同時間已有不同內容檔案時，第二個不匯入，標 `DUPLICATE_TIMESTAMP` 待管理者處理（R-02 已確認）。
- 解析失敗、頻道不存在等處理見 Spec 第 6 章。
- parser 以 `source_type` 區分（首版 `ymd_channel_time`），之後可加 RTLSDR-Airband 等命名規則。

### 5.3 去重

指紋（定案）：

1. 優先：`source_path` + `file_size` + `mtime`（快速）。
2. 內容確認：檔案 SHA-256（`content_hash`）。同一 hash 視為同一檔，即使路徑變更也不重複匯入。
3. 已匯入且指紋相同 → 跳過；路徑變更但 hash 相同 → 更新 `source_path`／`storage_key` 對應，不新建 recording。

### 5.4 整理與儲存

- 匯入後複製或硬連結至內部儲存布局：`{storage_root}/{channel_id}/{YYYY}/{MM}/{DD}/{recording_id}.mp3`。
- 原始 watch 目錄檔案：**保留不刪**（Q-15 已確認）。

### 5.5 匯入後

- 建立 recording（status=`imported`）。
- 建立 transcription（status=`pending`）並入佇列。

## 6. 轉錄工作佇列與重試

### 6.1 流程

1. Worker 取 `pending`／`retry` 工作。
2. 執行轉錄 → 寫入 full_text、segments。
3. 成功 → `completed`，公開 API 可見。
4. 失敗 → 記錄錯誤、`retry_count++`；若未超過上限 → 排程自動重試；超過 → `failed`，待手動重試。

### 6.2 重試策略（Q-14 已確認）

- 自動重試上限：**3** 次（失敗後進入 `retry_wait`，狀態機見 Spec 5.2）。
- 間隔：第 1 次失敗後 1 分、第 2 次失敗後 5 分；第 3 次失敗即 `failed`（P-05，2026-11-04 Bruce 確認；15 分間隔不使用）。
- 管理者可對 `failed`／任意未完成項觸發手動重試（重置為 `pending`，retry_count 歸零並寫 audit）。

### 6.3 轉錄引擎（Q-02 已確認）

| 方案 | 優點 | 缺點 | 適配 5500U／無 GPU／繁中無線電 |
|---|---|---|---|
| A. faster-whisper 本機（採用） | 無雲端費用、資料不出站、可離線 | CPU 較慢；需調模型大小 | medium／small 可跑；語言設 `zh`；無線電用語可能需事後人工改 |
| B. OpenAI Whisper API 等雲端 | 速度快、維運簡單 | 音訊外送、費用、需外網 | 品質通常較好；隱私與成本需接受 |
| C. 本機 faster-whisper + 可選雲端備援 | 彈性 | 複雜度高 | 進階選項 |

**已確認：A（faster-whisper 本機，`small` 起步，可升 `medium`，語言 `zh`）；B 雲端 API 為備案**。引擎以介面抽象，切換只改設定 `TRANSCRIBE_ENGINE`／`TRANSCRIBE_MODEL`。

### 6.4 切句與時間戳（設計定案，參數可調）

- 以引擎回傳的 segment／word 時間戳為準，合併為「句子」：以標點或停頓 > 400ms 切句。
- `start_ms`／`end_ms` 相對該 recording 起點，整數毫秒。
- 無標點時：依固定最大長度（如 12 秒）強制切段，避免單句過長。

### 6.5 管理者改字

- PATCH segment 或整段 full_text；直接覆寫，**不保留歷程**。
- 寫一筆 audit_log（action=`transcription.edit`）。

## 7. 前台更新

- **輪詢，間隔 10 分鐘**（Q-06 已確認）。
- 理由：通聯非即時聊天；10 分鐘足夠；實作與維運簡單，無需 SSE／WebSocket。
- 更新時保留使用者目前區間、縮放、頻道篩選狀態。

## 8. 音訊保留與清除

### 8.1 設定

- 全站單一 `audio_retention_days`（正整數）。
- 合法範圍 **1–365**，預設 **14**（Q-07 已確認）。

### 8.2 生效規則（Q-08 已確認）

- **不**在改設定時 bulk 重算每筆 `expires_at`。
- 清除排程每次執行時：刪除滿足  
  `recording.started_at < now_utc - retention_days` **且** `audio_present = true` 的音訊檔。
- 刪檔後：`audio_present=false`，中繼資料與逐字稿保留。
- 理由：規則單純、改天數立即影響下次排程結果，無需遷移欄位。

### 8.3 清除排程

- 每日 UTC+8 **03:00** 執行一次（Q-08 已確認）。
- 失敗重試與 audit：`recording.audio_purged`。

### 8.4 備份清除（後續階段，Q-09 延後）

- 首版不做 NAS 備份。後續若做，建議：NAS 備份採「應用層 dump＋仍存在的音訊檔」；已 purge 的音訊不再進入後續增量備份。舊備份保留週期內可能仍有過期檔，到期由備份保留策略自然淘汰（建議備份保留 ≥ 音訊保留）。

## 9. 網路、安全與管理者驗證

- 公開：Next 靜態／SSR＋公開 API＋音訊串流。
- 管理：`/admin` 與 `/api/admin/*` 僅允許內網／VPN CIDR（Nginx allow／deny）。
- 音訊：僅串流端點，關閉目錄列表；不設下載專用 API；Response 一律 `Content-Disposition: inline`。

### 9.1 管理者驗證（Q-04 已確認：A）

| 方案 | 說明 |
|---|---|
| **A（採用）** | Nginx basic auth（單一帳密）＋內網限制。實作快、夠用。 |
| B | 應用層單一 admin 帳密（bcrypt）＋ session／JWT＋內網限制。 |

**採用 A**。帳密存於 Nginx `htpasswd`；audit 操作者名稱取自 basic auth user。

## 10. 部署、打包、備份、監控

### 10.1 首版部署：Proxmox VM＋systemd（定案）

Q-03 已確認首版**不做**打包、安裝、升級、備份、還原腳本。採最簡單做法：

- VM：Debian 12／Ubuntu 24.04；以套件安裝 PostgreSQL、Nginx、ffmpeg、Python、Node.js。
- 程式自 GitHub `brucewang-tw/radio-timeline` 手動 `git pull`。
- systemd 服務：`radio-api`（uvicorn）、`radio-worker`（匯入／轉錄／排程）、`radio-web`（Next.js）；Nginx、PostgreSQL 用系統服務。
- 設定放 `/etc/radio-timeline/env`；更新流程與步驟寫在 README（手動）。

### 10.2 打包選項（後續階段，測試穩定後再評估；保留原設計思路）

| 選項 | 內容 | 優缺點 |
|---|---|---|
| **建議 A：Docker Compose＋腳本** | `docker-compose.yml`（web、api、worker、db、nginx）＋ `install.sh`／`upgrade.sh`／`backup.sh`／`restore.sh` | 可重複、文件化、跨 VM 易搬；學習成本低 |
| B：Proxmox VM 範本（cloud-init） | 預裝整套服務的 VM template | 還原快；版本升級與組態差異較難管 |
| C：A＋匯出 template 雙軌 | Compose 為準，另做一份 golden VM | 彈性最高、維護成本最高 |

後續評估時建議 A。理由：可重複部署；升級＝拉映像＋跑 upgrade 腳本；與手動更新策略一致。

### 10.3 NAS 備份（後續階段，Q-09 延後）

- 每日備份：PostgreSQL dump＋設定檔＋（可選）仍存在的音訊目錄同步至 NAS。
- `backup.sh` 寫入帶時間戳目錄；`restore.sh` 支援指定時間點還原。

### 10.4 基本監控

- `GET /api/health`：db、disk、queue 深度、最近匯入／轉錄狀態摘要。
- 服務日誌集中至 journald。
- 磁碟用量告警：超過閾值（85%，Q-16 已確認）寫 log。
- 不強制上完整 Prometheus／Grafana（首版可省略）。

## 11. API 一覽（與 Spec 一致）

公開：

- `GET /api/health`
- `GET /api/channels`
- `GET /api/recordings`
- `GET /api/recordings/{id}/transcription`
- `GET /api/recordings/{id}/audio`

管理（內網＋驗證）：

- `GET|POST /api/admin/channels`；`GET|PATCH|DELETE /api/admin/channels/{id}`
- `POST /api/admin/transcriptions/{id}/retry`
- `PATCH /api/admin/segments/{id}`（改句子）；`PATCH /api/admin/transcriptions/{id}`（僅無 segments 時改全文）
- `GET|POST /api/admin/import-jobs`（列表／手動觸發掃描）
- `GET|PUT /api/admin/settings/retention`
- `GET /api/admin/audit-logs`

完整 schema 見 Spec 第 7 章。

## 12. 句子播放行為（Q-13 已確認）

- 點擊句子：seek 至 `start_ms` 播放。
- 播至 `end_ms` **停止**，不自動接續（避免使用者以為在聽下一句）。可再點下一句。

## 13. 待決設計議題

無未決事項（Q-01–Q-16、R-01、R-02 均已確認）。容量以 10 頻道、每日 5GB 以內估算（Q-10），14 天保留約需 70GB 音訊空間，建議 VM 磁碟預留 ≥ 150GB。

後續階段（已確認延後）：打包（10.2，Q-03）、NAS 備份（10.3，Q-09）、網域／TLS 正式上線（Q-11，首版僅內網測試）。

## 變更紀錄

- 0.4.1（2026-11-04）：6.2 重試間隔改為 1／5 分，第 3 次失敗即 failed（P-05）。
- 0.4：Q-05/06/08/10/11/13/14/15/16、R-01/R-02 定案；移除所有「建議，待確認」；第 13 章改無未決事項；狀態改定稿。
- 0.3：轉錄、驗證、保留天數定案；匯入改為 `/audio/YYYY/MM/DD/{頻道代號}_{YYYYMMDD}_{HHMMSS}.mp3`（建議待確認）；首版部署改 VM＋systemd；打包、NAS 備份移至後續階段；移除 admin_users。
- 0.2：依 PRD 第 11 章重寫匯入、轉錄佇列、audit、部署打包、監控、輪詢；補引擎與驗證候選建議。
- 0.1：初始架構草案。
