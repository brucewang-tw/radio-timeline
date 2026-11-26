# 變更紀錄

產品版本以根目錄 `VERSION` 為準，採用語意化版本。這裡從 M8、M9 開始記；更早的 A 版沒有獨立版號。

## 0.9.0 — 2026-11-19

### M8 航空頻匯入

- 掃描路徑 `{頻率目錄}/YYYY/MM/DD/{template}_{日期}_{時間}.mp3` 走 airband。頻率目錄 6 位除以 1000、7 位除以 10000。template 可含底線與中文。檔名時間讀 `settings.import_timezone`（預設 UTC，可改 Asia/Taipei）。
- 舊版 `{YYYY}/{MM}/{DD}/{channel_key}_{日期}_{時間}.mp3` 維持台北時間，不改已經寫入的 `started_at`。
- 掃描到尚未建檔的有效頻道會自動建立並上線。已停用的頻道不改名、不重新啟用。已啟用的頻道不覆寫。
- `GET`／`PUT /api/admin/settings/import-source`：匯入根目錄與 airband 時區。路徑必須在 `IMPORT_ALLOWED_BASES` 內，而且當時存在、可讀。儲存不掃描、不掛載。
- 管理頁「錄音來源」。
- `tests/fixtures/export/` 可跑完整匯入（6 位、7 位、中文、共用 template）。

### M9 測試資料與版本

- `channels.is_test`、`recordings.is_test`。既有 `demo/` 錄音在 migration 時標成測試資料；共用示範頻道不標。
- `GET`／`DELETE /api/admin/test-data` 與 `python -m worker test-data`。刪除必須帶 `confirm` 為 `DELETE-TEST-DATA`。只刪測試錄音、逐字稿、句子與儲存區複本；匯入目錄原檔與 `is_test=false` 不動。測試頻道要等沒有任何錄音才刪。
- 管理頁「測試資料」顯示筆數。送出前必須輸入 `DELETE-TEST-DATA`；完成後顯示刪除筆數。
- 根目錄 `VERSION` 與本紀錄。`GET /api/health` 增加 `version`（讀不到 `VERSION` 時為 `unknown`，health 仍照常回應）。
- 既有 Alembic migration 可在空資料庫 `upgrade head`、`downgrade base`、再 `upgrade head`。
- `deploy/build_release.sh` 產出 `radio-timeline-0.9.0.tar.gz`（含已建置前端與自檢音檔）。`--with-model` 另產離線包，內含 `models/faster-whisper-small/`。
- `install.sh --mode test|prod` 裝到 `/opt/radio-timeline/releases/{VERSION}`，`current` 指向它。既有密碼不覆寫。只有 test 種示範資料。模型放到 `MODEL_DIR`；`TRANSCRIBE_MODEL_PATH` 有值時優先。自檢失敗結束碼 4。
- 正式模式在切換服務前拒絕弱管理密碼，以及 `ADMIN_ALLOW_CIDRS` 的 `0.0.0.0/0`、`::/0`（結束碼 3）。test 模式只警告。`TLS_MODE` 可為 `none`、`selfsigned`、`custom`；`letsencrypt` 尚未支援。HTTPS 時 80 轉 443，管理路徑仍要白名單與 htpasswd。
- `radio-backup.timer` 每日 04:00（台北）把資料庫、逐字稿與設定備份到 `BACKUP_ROOT`，預設保留 14 份。不含音訊。失敗寫 `backup.failed`。
- `deploy/restore.sh` 可從一份備份還原。已有資料必須加 `--force`。`--with-config` 才覆蓋設定檔。`audio-reconcile --apply` 把缺檔錄音標成不存在並寫 `recording.audio_missing`。
- `deploy/upgrade.sh` 升級前先備份。失敗會退回上一版；同版本不會覆蓋正在使用的 release 目錄。
- 告警（TK-56）：`alert_events` 記錄未解除項目。`log` 必定啟用，`ALERT_CHANNELS` 可再加 telegram、email、webhook。同一告警預設 60 分鐘內不重送，恢復時送「已解除」。每 5 分鐘檢查匯入目錄、太久沒有真實錄音（預設 120 分鐘）與最近一次匯入失敗；磁碟 ≥ 85% 另送 `disk.high`。備份或升級失敗也會告警。`GET /api/health` 增加 `last_recording_at`、`open_alerts`。管理頁「維運」可看未解除告警並送測試通知。
- 轉錄速度（TK-57）：完成的轉錄寫入 `processing_ms`（不含排隊）。`GET /api/admin/metrics/transcription` 回 RTF、積壓與是否跟得上。最舊 pending 超過 `BACKLOG_ALERT_MINUTES`（預設 60）送 `transcribe.backlog`。`python -m worker bench` 用樣本音檔量 RTF，不寫資料庫。

### 修正

- htpasswd 明文檢查只看每一行的雜湊欄。帳號與密碼相同不再被誤判為明文；雜湊不是 bcrypt 或 apr1 仍會拒絕。
