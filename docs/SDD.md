# SDD｜無線電噗浪系統設計文件

- 文件版本：0.2（依 PRD 0.3／第 11 章確認項重寫）
- 日期：2026-11-04
- 狀態：架構草案；標「建議，待 Bruce 確認」者非定案
- 對應：PRD 0.3、Spec 0.2

## 1. 設計目標與限制

- 公開時間軸＋完整逐字稿＋句子級播放。
- 音訊來源：RTLSDR-Airband VOX MP3（掃描匯入）；保留其他來源擴充。
- 管理後台僅 VPN／內網：頻道 CRUD、保留天數、文字修改、重試轉錄、audit log。
- 部署：Proxmox VM 測試 → 可打包重複部署；NAS 備份；基本監控；手動更新。
- 硬體參考環境：迷你主機 AMD Ryzen 5 5500U、32GB RAM、無獨立 GPU（轉錄選型須考量）。

## 2. 建議技術架構

| 層次 | 建議方案 | 職責 | 狀態 |
|---|---|---|---|
| 前端 | Next.js + TypeScript | 公開站、時間軸、逐字稿、管理介面 | 建議 |
| 時間軸 | 自製 SVG／Canvas | 固定泳道、混合式區塊、縮放／區間 | 建議 |
| API | FastAPI（Python） | 公開 API、管理 API、串流 | 建議 |
| 資料庫 | PostgreSQL | 中繼資料、逐字稿、設定、audit | 建議 |
| 音訊儲存 | 本機磁碟（可掛 NAS） | MP3 檔案；串流由 API 提供 | 建議 |
| 播放 | HTML5 Audio + HTTP Range | 句子定位播放 | 建議 |
| 匯入／排程 | 背景 worker＋cron／APScheduler | 掃描、轉錄佇列、清除、備份 | 建議 |
| 反向代理 | Nginx | TLS、公開／管理路徑分離 | 建議 |
| 部署 | Docker Compose＋安裝腳本 | 見第 10 章 | **建議，待確認 Q-03** |

## 3. 邏輯架構

``` text
RTLSDR-Airband VOX → MP3 目錄（本機／NAS）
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

### 4.8 admin_users（若採應用層帳密）

單一管理者帳號即可；若採 Nginx basic auth，此表可省略（**建議，待確認 Q-04**）。

## 5. 匯入服務

### 5.1 掃描

- 設定一或多個 watch 根目錄（本機路徑或 NAS 掛載點）。
- 排程定期掃描（建議預設每 **5 分鐘**，**建議，待確認**）。
- 僅處理 `.mp3`（首版）；其他副檔名忽略並可記 log。

### 5.2 解析頻道與時間

- 依路徑與檔名規則解析 `channel_key`、`started_at`（必要時 `ended_at`／duration）。
- **檔名格式與頻道對應規則尚未由 Bruce 提供** → Q-05。建議預設假設（待確認）：
  - 路徑含頻道目錄，如 `{root}/{channel_key}/{YYYY}/{MM}/{DD}/xxx.mp3`
  - 或檔名含時間戳，如 `{channel_key}_{YYYYMMDD}_{HHMMSS}.mp3`
- 解析失敗：記入 import_job 錯誤，不寫入 recording。

### 5.3 去重

建議指紋（**建議，待確認**）：

1. 優先：`source_path` + `file_size` + `mtime`（快速）。
2. 內容確認：檔案 SHA-256（`content_hash`）。同一 hash 視為同一檔，即使路徑變更也不重複匯入。
3. 已匯入且指紋相同 → 跳過；路徑變更但 hash 相同 → 更新 `source_path`／`storage_key` 對應，不新建 recording。

### 5.4 整理與儲存

- 匯入後複製或硬連結至內部儲存布局：`{storage_root}/{channel_id}/{YYYY}/{MM}/{DD}/{recording_id}.mp3`（建議）。
- 原始 watch 目錄檔案：預設**保留不刪**（建議，避免干擾 RTLSDR-Airband 工作流）。

### 5.5 匯入後

- 建立 recording（status=`imported`）。
- 建立 transcription（status=`pending`）並入佇列。

## 6. 轉錄工作佇列與重試

### 6.1 流程

1. Worker 取 `pending`／`retry` 工作。
2. 執行轉錄 → 寫入 full_text、segments。
3. 成功 → `completed`，公開 API 可見。
4. 失敗 → 記錄錯誤、`retry_count++`；若未超過上限 → 排程自動重試；超過 → `failed`，待手動重試。

### 6.2 重試策略（建議，待確認）

- 自動重試上限：**3** 次（失敗後進入 `retry_wait`，狀態機見 Spec 5.2）。
- 間隔：指數退避，如 1 分、5 分、15 分。
- 管理者可對 `failed`／任意未完成項觸發手動重試（重置為 `pending`，retry_count 可選擇歸零或保留；建議歸零並寫 audit）。

### 6.3 轉錄引擎候選（Q-02）

| 方案 | 優點 | 缺點 | 適配 5500U／無 GPU／繁中無線電 |
|---|---|---|---|
| A. faster-whisper 本機（建議） | 無雲端費用、資料不出站、可離線 | CPU 較慢；需調模型大小 | medium／small 可跑；語言設 `zh`；無線電用語可能需事後人工改 |
| B. OpenAI Whisper API 等雲端 | 速度快、維運簡單 | 音訊外送、費用、需外網 | 品質通常較好；隱私與成本需接受 |
| C. 本機 faster-whisper + 可選雲端備援 | 彈性 | 複雜度高 | 進階選項 |

**建議預設：A（faster-whisper 本機，模型 `small` 或 `medium`，語言 `zh`）**。理由：自有伺服器、內網資料、無 GPU 仍可跑；失敗可重試與人工改字。

### 6.4 切句與時間戳（建議，待確認）

- 以引擎回傳的 segment／word 時間戳為準，合併為「句子」：以標點或停頓 > 400ms 切句。
- `start_ms`／`end_ms` 相對該 recording 起點，整數毫秒。
- 無標點時：依固定最大長度（如 12 秒）強制切段，避免單句過長。

### 6.5 管理者改字

- PATCH segment 或整段 full_text；直接覆寫，**不保留歷程**。
- 寫一筆 audit_log（action=`transcription.edit`）。

## 7. 前台更新

- **建議採輪詢，間隔 10 分鐘**（建議，待確認 Q-06）。
- 理由：通聯非即時聊天；10 分鐘足夠；實作與維運簡單，無需 SSE／WebSocket。
- 更新時保留使用者目前區間、縮放、頻道篩選狀態。

## 8. 音訊保留與清除

### 8.1 設定

- 全站單一 `audio_retention_days`（正整數）。
- 合法範圍建議：**1–365**，預設 **30**（建議，待確認 Q-07）。

### 8.2 生效規則（建議，待確認 Q-08）

- **不**在改設定時 bulk 重算每筆 `expires_at`。
- 清除排程每次執行時：刪除滿足  
  `recording.started_at < now_utc - retention_days` **且** `audio_present = true` 的音訊檔。
- 刪檔後：`audio_present=false`，中繼資料與逐字稿保留。
- 理由：規則單純、改天數立即影響下次排程結果，無需遷移欄位。

### 8.3 清除排程

- 建議每日 UTC+8 **03:00** 執行一次（建議，待確認）。
- 失敗重試與 audit：`recording.audio_purged`。

### 8.4 備份清除（Q-09）

- 建議：NAS 備份採「應用層 dump＋仍存在的音訊檔」；已 purge 的音訊不再進入後續增量備份。舊備份保留週期內可能仍有過期檔，到期由備份保留策略自然淘汰（建議備份保留 ≥ 音訊保留）。

## 9. 網路、安全與管理者驗證

- 公開：Next 靜態／SSR＋公開 API＋音訊串流。
- 管理：`/admin` 與 `/api/admin/*` 僅允許內網／VPN CIDR（Nginx allow／deny）。
- 音訊：僅串流端點，關閉目錄列表；不設下載專用 API；建議 Response `Content-Disposition: inline`。

### 9.1 管理者驗證（建議，待確認 Q-04）

| 方案 | 說明 |
|---|---|
| **建議 A** | Nginx basic auth（單一帳密）＋內網限制。實作快、夠用。 |
| B | 應用層單一 admin 帳密（bcrypt）＋ session／JWT＋內網限制。 |

**建議預設：A**。理由：單管理者、內網已隔絕，basic auth 足夠；audit 仍由應用記錄操作者名稱（來自 basic auth user）。

## 10. 部署、打包、備份、監控

### 10.1 環境

1. 開發／測試：Proxmox VM。
2. 完成後可打包重複部署。

### 10.2 打包選項（Q-03）

| 選項 | 內容 | 優缺點 |
|---|---|---|
| **建議 A：Docker Compose＋腳本** | `docker-compose.yml`（web、api、worker、db、nginx）＋ `install.sh`／`upgrade.sh`／`backup.sh`／`restore.sh` | 可重複、文件化、跨 VM 易搬；學習成本低 |
| B：Proxmox VM 範本（cloud-init） | 預裝整套服務的 VM template | 還原快；版本升級與組態差異較難管 |
| C：A＋匯出 template 雙軌 | Compose 為準，另做一份 golden VM | 彈性最高、維護成本最高 |

**建議預設：A**。理由：符合「可打包、可重複部署」；升級＝拉映像＋跑 upgrade 腳本；與手動更新策略一致。

### 10.3 NAS 備份（建議，待確認頻率 Q-09）

- 每日備份：PostgreSQL dump＋設定檔＋（可選）仍存在的音訊目錄同步至 NAS。
- `backup.sh` 寫入帶時間戳目錄；`restore.sh` 支援指定時間點還原。

### 10.4 基本監控

- `GET /api/health`：db、disk、queue 深度、最近匯入／轉錄狀態摘要。
- 容器／服務日誌集中至檔案或 journald。
- 磁碟用量告警：超過閾值（建議 85%）寫 log／可選 webhook（細節待確認）。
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

## 12. 句子播放行為（建議，待確認 Q-13）

- 點擊句子：seek 至 `start_ms` 播放。
- 建議播至 `end_ms` **停止**，不自動接續（避免使用者以為在聽下一句）。可再點下一句。

## 13. 待決設計議題（對應 Q）

見《待確認事項.md》。本文所有「建議」均非定案，待 Bruce 逐項同意或修改。

## 變更紀錄

- 0.2：依 PRD 第 11 章重寫匯入、轉錄佇列、audit、部署打包、監控、輪詢；補引擎與驗證候選建議。
- 0.1：初始架構草案。
