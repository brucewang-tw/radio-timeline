# radio-timeline
English README: [README.md](README.md).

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

匯入路徑（TK-43）依掃描根目錄的相對路徑分派。`{root}/{六或七位數字}/YYYY/MM/DD/{template}_{YYYYMMDD}_{HHMMSS}.mp3` 為 `airband`：`channel_key` 是頻率目錄，6 位除以 1000、7 位除以 10000（118100 → 118.1、4856125 → 485.6125）。template 可含底線與中文，不當頻道代號。檔名時間讀 `settings.import_timezone`（預設 UTC，可改 Asia/Taipei）。`{root}/YYYY/MM/DD/{channel_key}_{YYYYMMDD}_{HHMMSS}.mp3` 仍是舊版，時間固定 Asia/Taipei。頻率目錄長度不對或含非數字為 `BAD_FREQ_DIR`，不匯入。目錄日期與檔名不符仍以檔名為準，記 `DIR_DATE_MISMATCH`。`recording.source_type` 寫實際用到的解析器。

掃描到尚未建檔的有效 `channel_key` 會自動建立並上線（TK-44）。airband 的名稱用該頻道第一次見到的 template，並寫入推導出的頻率；舊版路徑的名稱就是 `channel_key`，頻率留空。`sort_order` 為目前最大值加 1。audit 為 `channel.create`、actor=`system`。已停用的頻道維持停用，不改名、不重新啟用。已啟用的頻道不覆寫名稱、頻率或排序。同一輪同一個 key 只建一次；後面的音訊若失敗（例如壞檔），頻道仍保留。測試 VM 的 `/audio` 是舊版 `YYYY/MM/DD/{channel_key}_...` 結構；部署這版之後，任何尚未建檔的 `channel_key` 都會被自動建立。

`IMPORT_ROOTS`（逗號分隔）只在資料庫沒有非空的 `settings.import_roots` 時當作掃描根目錄。`IMPORT_ALLOWED_BASES`（冒號或逗號分隔，預設 `/audio`）只限制 `/admin/import-source` 能改選到哪些絕對路徑。`settings.import_timezone` 預設 `UTC`，只能是 `UTC` 或 `Asia/Taipei`，只影響之後新進來的 airband；舊版路徑仍固定台北時間，也不會回去改已經寫入的 `started_at`。排程、手動觸發和 `import-once` 都讀資料庫；有非空 `import_roots` 就蓋過 `IMPORT_ROOTS`。

實驗室機器就位後，建議把 `lab:/export` 以唯讀 NFS 掛到獨立路徑（例如 `/mnt/lab-export`），把該路徑加進 `IMPORT_ALLOWED_BASES`，再到管理頁「錄音來源」改選。不要直接蓋到測試 VM 既有的 `/audio` 上。這份程式沒有做掛載。仿造的目錄在 `tests/fixtures/export/`（6 位、7 位、中文、以及 121600／121700 共用的 TPE_Ground），整合測試用它跑完整匯入。
自動重試：第 1 次失敗 1 分鐘後、第 2 次失敗 5 分鐘後重試，第 3 次失敗即 failed；單檔逾時 max(音長×5, 120 秒)。

## 辨識準確度與回歸樣本（TK-59）

`EVAL_ROOT` 預設 `/var/lib/radio-timeline/eval`，可用環境變數 `EVAL_ROOT` 或 `--set` 改。它不在 `STORAGE_ROOT`（`/var/lib/radio-timeline/audio`）底下。兩邊路徑重疊時 `eval-cer` 結束碼 2。掃描到這個目錄裡的 mp3 不會匯入；音訊 API 即使資料庫的 `storage_key` 指到這裡也回 404。不要把 `EVAL_ROOT` 設成 `IMPORT_ROOTS`，也不要把樣本複製進匯入目錄、`STORAGE_ROOT` 或 `web/`。

```bash
uv run python -m worker eval-cer --model small
uv run python -m worker eval-cer --set /var/lib/radio-timeline/eval --json /tmp/cer.json
```

樣本集是 `EVAL_ROOT/manifest.jsonl`，一行一個 JSON：`{"file": "相對 EVAL_ROOT 的路徑", "reference": "標準答案"}`。`file` 不可為絕對路徑，也不可用 `..` 離開目錄。正式樣本以 30 段起步；少於 30 段仍會算完，並在標準錯誤印出提醒。

CER 比對前，標準答案與模型輸出都去掉標點與空白，再用 OpenCC `s2twp` 轉成台灣繁體。每段 CER ＝ Levenshtein 字距離 ÷ 標準答案字數。整體 CER ＝ 全部距離加總 ÷ 全部標準答案字數。標準輸出每個檔一行，最後一行是 `overall`。`--json` 另存距離、字數、CER、模型輸出與正規化後的文字，供日後比較。這支指令不寫資料庫。

標註：先跑一輪，把 JSON 裡的 `hypothesis` 當初稿。模型輸出只是初稿，由 Bruce 校正後才寫進 `reference` 當標準答案。不要把模型輸出直接當成標準答案。

回歸樣本在 `tests/fixtures/regression/`（`manifest.json` 加上少量 mp3，合計不超過 20 段、20MB）。檔名是 `{channel_key}_{YYYYMMDD}_{HHMMSS}.mp3`，並放在 airband 路徑 `{頻率目錄}/YYYY/MM/DD/`，這樣匯入會得到 `channel_key`、`frequency_mhz` 與 `started_at`。manifest 記錄每段的預期頻道、頻率、`started_at`（UTC、結尾 Z、無毫秒）、`duration_ms` 與容差。目前這四段是合成音，真實 Airband 錄音還沒到位。

補入真實錄音時：用同樣的檔名與目錄規則換掉 mp3，單次仍維持 20 段與 20MB 以內；用 ffprobe 量到的長度更新 `duration_ms`（容差看容器與串流的差距，合成檔用 80 毫秒）。`started_at` 要與檔名時間加上 `import_timezone` 一致。不要把這些檔放進 `EVAL_ROOT`、`STORAGE_ROOT` 或任何網頁目錄。改完跑 `uv run pytest worker/tests/test_regression_set.py`。這個測試只建暫存資料庫與暫存 `STORAGE_ROOT`，不寫正式庫。

## 部署與更新（TK-25）

目錄、帳號與服務位置見 [`deploy/VM_SETUP.md`](deploy/VM_SETUP.md)。M9 驗收狀態見 [`deploy/ACCEPTANCE_M9.md`](deploy/ACCEPTANCE_M9.md)。服務跑在 `/opt/radio-timeline/current`。設定都在 `/etc/radio-timeline/env`（600，root）。改完環境檔後 `sudo systemctl restart radio-api radio-worker`。若改了 `ADMIN_ALLOW_CIDRS` 或管理帳號，再跑一次 `sudo bash deploy/install.sh`（或至少重跑其中的 provision 並 `sudo nginx -t && sudo systemctl reload nginx`）。`radio-api` 與 `radio-worker` 都以 `radio` 執行，匯入目錄要讓 `radio` 可讀。

### 安裝

```bash
bash deploy/build_release.sh
# dist/radio-timeline-0.9.0.tar.gz
# 程式、uv.lock、已建置前端、deploy/、VERSION、CHANGELOG.md、deploy/stt-selftest.mp3

bash deploy/build_release.sh --with-model
# 另產 dist/radio-timeline-0.9.0-offline.tar.gz，多含 models/faster-whisper-small/
```

在 VM 上解開後：

```bash
sudo bash .../deploy/install.sh --mode test
sudo bash .../deploy/install.sh --mode prod
```

`--mode test` 會種示範資料。`--mode prod` 不種。沒有帶 `--mode` 時，新環境的 `RADIO_MODE` 是 `test`；環境檔已有 `RADIO_MODE` 就沿用，不覆寫。明確帶了 `--mode` 卻和環境檔不同時，結束碼 1，任何變更前停止。

正式模式在切換 `current` 之前檢查管理密碼與 `ADMIN_ALLOW_CIDRS`。帳號與密碼相同、少於 12 字、或在常見弱密碼清單，以及來源含 `0.0.0.0/0` 或 `::/0`，結束碼 3，訊息不含密碼。test 模式只印警告並繼續。功能測試用的管理帳密只放在該機環境檔，不要寫進倉庫；正式模式會拒絕弱密碼。

離線包裡的模型會複製到 `MODEL_DIR`（預設 `/var/lib/radio-timeline/models`）。`TRANSCRIBE_MODEL_PATH` 還是空的才寫上路徑；已有值不覆寫。沒有模型就依 `TRANSCRIBE_MODEL`（預設 `small`）線上下載。模型缺失或損壞、或 `deploy/selftest_stt.sh` 自檢失敗（空結果或超過 120 秒），結束碼 4。自檢音檔是合成短句，不是真實通聯。

git archive 或已經用扁平目錄裝在 `/opt/radio-timeline` 的機器，不必先打包：在來源目錄 `sudo bash deploy/install.sh --mode test`。腳本會收成 `releases/{VERSION}` 加 `current`，保留資料庫、環境檔已有密碼、htpasswd 與 `STORAGE_ROOT`。

安裝會建立 `EVAL_ROOT`（預設 `/var/lib/radio-timeline/eval`），`install -d -o radio -g radio -m 750`。這個目錄不在 `STORAGE_ROOT` 底下。虛擬環境是 `uv sync --frozen --no-dev --extra worker`。

### 升級

已安裝的機器用 `upgrade.sh`，不要對正在使用的 release 再跑 `install.sh` 去蓋掉它。

```bash
bash deploy/build_release.sh
sudo bash /opt/radio-timeline/current/deploy/upgrade.sh /path/to/radio-timeline-0.9.0.tar.gz
```

成功時先印 `upgrade.backup:`（備份目錄），最後是 `upgrade.ok:`（新的 release 路徑）。同版本不會覆蓋正在使用的目錄，新目錄是 `releases/{VERSION}-{UTC 時間戳}`。

失敗會寫 `upgrade.failed`，把資料庫退回升級前的 Alembic revision，`current` 指回舊版並重啟。若資料庫退不回去，服務停住，並印出剛才的備份目錄與 `restore.sh --from ... --force`。環境檔只補缺鍵（含 `EVAL_ROOT`），不覆寫、不印出密碼。升級也會建立 `EVAL_ROOT` 目錄（預設同上，權限 750，root 執行時擁有者 `radio:radio`），不刪裡面已有的檔案。

升級成功後最多留下 3 個 release：這次新裝的、升級前 `current` 指到的，其餘再依修改時間由新到舊補滿 3 個，多的刪除。

### 備份

`radio-backup.timer` 每天 04:00（Asia/Taipei）執行 `deploy/backup.sh`。備份在 `BACKUP_ROOT`（預設 `/var/backups/radio-timeline`），每份目錄是 `YYYYMMDDTHHMMSSZ`，內有 `db.dump`、`transcripts.jsonl`、`config/`（環境檔與 htpasswd）和 `manifest.json`。目錄 700、檔案 600。`BACKUP_KEEP` 預設 14（允許 1–365），只刪這個目錄裡該格式的完整備份。音訊不備份。失敗時結束碼非 0，並寫 `backup.failed`。

### 還原

```bash
sudo bash deploy/restore.sh --from /var/backups/radio-timeline/YYYYMMDDTHHMMSSZ
sudo bash deploy/restore.sh --from DIR --force
sudo bash deploy/restore.sh --from DIR --with-config --force
```

先核對 manifest 的 SHA-256，再看資料庫。頻道、錄音、逐字稿、句子、匯入工作或 audit 任一有資料，就必須加 `--force` 才會覆蓋；校驗失敗或拒絕覆蓋時不停服務。通過後才停 `radio-api`、`radio-worker`、`radio-web`，並先把現況 `pg_dump` 到 `BACKUP_ROOT/.restore-safety-*`（不進每日輪替）。接著 drop／create、`pg_restore`、`alembic upgrade head`、`audio-reconcile --apply`、啟動、等 health，再比對各表筆數。缺檔的錄音會變成 `audio_present=false`，並多一筆 `recording.audio_missing` audit。`--with-config` 才覆蓋環境檔與 htpasswd（600）。從零還原演練見驗收狀態，這次沒有在拋棄式 VM 上做。

### 告警

`ALERT_CHANNELS` 預設 `log`。`log` 必定啟用。可再加 `telegram`、`email`、`webhook`（逗號分隔）。下面只列環境鍵名稱，值留在 `/etc/radio-timeline/env`，不要寫進文件或日誌。

| 管道 | 需要的鍵 | 預設 |
|---|---|---|
| log | 無 | 始終啟用 |
| telegram | `ALERT_TELEGRAM_BOT_TOKEN`、`ALERT_TELEGRAM_CHAT_ID` | 空 |
| email | `ALERT_SMTP_HOST`、`ALERT_SMTP_PORT`、`ALERT_SMTP_USER`、`ALERT_SMTP_PASSWORD`、`ALERT_EMAIL_TO` | port `587`，其餘空 |
| webhook | `ALERT_WEBHOOK_URL` | 空 |

| 鍵 | 預設 | 說明 |
|---|---|---|
| `ALERT_REPEAT_MINUTES` | `60` | 同一則未解除告警的重送間隔 |
| `STALE_IMPORT_MINUTES` | `120` | 太久沒有真實錄音就告警 |
| `BACKLOG_ALERT_MINUTES` | `60` | 最舊 pending 轉錄超過這個時間就送 `transcribe.backlog` |

任一管道失敗只記 log，不中斷其他管道，也不把 token 或密碼寫進 log。管理頁「維運」可看未解除告警並送測試通知。

### 量測

這三支指令的 `--model` 省略時沿用環境。`bench` 與 `eval-cer` 不寫資料庫。`capacity` 只讀錄音與磁碟。

```bash
python -m worker bench
python -m worker bench --model small --samples /path/to/clips
python -m worker capacity
python -m worker capacity --days 14
python -m worker eval-cer
python -m worker eval-cer --model small --set /var/lib/radio-timeline/eval --json /tmp/cer.json
```

`bench` 省略 `--samples` 時用 `deploy/stt-selftest.mp3`，輸出 RTF。`capacity` 的 `--days` 須為正整數，預設 7；近 N 天真實錄音的時間跨度不足 N 天，或沒有真實錄音時，輸出標示「樣本不足」。`eval-cer` 省略 `--set` 時用 `EVAL_ROOT`。正式樣本以 30 段起步；少於 30 段仍會算完，並在標準錯誤印出提醒。比對規則、標註方式與回歸樣本見上方 TK-59。

## 管理端存取（TK-32，F-016）

`/admin` 與 `/api/admin` 只允許 `ADMIN_ALLOW_CIDRS`（Nginx `allow`／`deny`），並且要 htpasswd basic auth。公開路徑（`/`、`/api/health`、`/api/channels`、`/api/recordings`、音訊）不驗證。清單外的來源 IP 回 403（有沒有帶帳密都一樣）；清單內沒帶帳密回 401。判斷用的是 Nginx 看到的 `$remote_addr`，不採用客戶端自己送的 `X-Forwarded-For`。

| 鍵 | 預設 | 說明 |
|---|---|---|
| `ADMIN_USER` | `admin` | basic auth 使用者。改了之後重跑 install.sh |
| `ADMIN_PASSWORD` | install.sh 以 `openssl rand -base64 24` 產生一次 | 只寫在 `/etc/radio-timeline/env`（600）。已有非空值就不輪替，腳本不印出。請在 VM 上直接看該檔，不要貼到別處 |
| `ADMIN_ALLOW_CIDRS` | `127.0.0.1,::1,192.168.0.0/16,10.0.0.0/8,172.16.0.0/12` | 逗號分隔。含本機、常見家用網段與 VPN（含 WireGuard 常用的 10/8、172.16/12）。正式模式拒絕 `0.0.0.0/0` 與 `::/0` |
| `TLS_MODE` | `none` | `none` 維持 HTTP。`selfsigned` 由 install 產生自簽憑證（已存在不覆寫，金鑰 600）。`custom` 使用下面兩個路徑。`letsencrypt` 尚未支援 |
| `TLS_CERT_PATH` | `/etc/radio-timeline/tls/radio-timeline.crt` | 自簽或自備憑證 |
| `TLS_KEY_PATH` | `/etc/radio-timeline/tls/radio-timeline.key` | 私鑰 |
| `TLS_DOMAIN` | `radio-timeline` | 自簽憑證的 CN |

`--mode prod` 在切換 `current` 與服務之前檢查管理密碼與來源。帳號與密碼相同、`admin` 這類常見弱密碼、或長度少於 12，以及 `ADMIN_ALLOW_CIDRS` 含 `0.0.0.0/0` 或 `::/0`，安裝結束碼 3，訊息不包含密碼。`--mode test` 只印警告並繼續。功能測試用的管理帳密只放在該機環境檔，不要寫進倉庫；正式模式會拒絕弱密碼。沒有帶 `--mode` 時沿用環境檔的 `RADIO_MODE`，不會覆寫它。若明確帶了 `--mode` 但和環境檔不同，安裝在任何變更前以結束碼 1 停止；請改環境檔的 `RADIO_MODE`，或不帶 `--mode`。其中一邊是 `prod` 時，不會降級成 `test` 繼續。

備份、還原與升級的指令見上面「部署與更新」。`TLS_MODE` 不是 `none` 時，80 轉到 443；`/admin` 與 `/api/admin` 在 443 仍要內網白名單與 htpasswd。

- htpasswd：`/etc/nginx/radio-timeline.htpasswd`（640 `root:www-data`），由 install.sh 從環境檔產生，不進 git。
- allow 清單：`/etc/nginx/snippets/radio-timeline-admin-allow.conf`。
- Nginx 把 `$remote_user` 轉成 `X-Remote-User`。API 的 `require_actor` 讀這個標頭（沒有或空白 → 401 `UNAUTHORIZED`）。沒有應用層帳號表。
- 骨架：`GET /api/admin/whoami` → `{"actor":"<使用者>"}`。`GET /api/admin/audit-logs`（TK-33）可依 `from`／`to`／`action` 查操作紀錄並分頁（`page_size` ≤ 200）。寫入用 `api.app.audit.write_audit`，summary 只存前後值。
- 頻道（TK-34／TK-44）：`GET /api/admin/channels` 含停用頻道；`POST`、`GET`／`PATCH`／`DELETE /api/admin/channels/{id}`。`channel_key` 存小寫，重複回 409；已有錄音時刪除回 409（請改停用）。成功的新增、修改、刪除各寫一筆 audit。公開 `GET /api/channels` 仍只回啟用頻道。掃描遇到尚未建檔的有效代號會自動建立（見上方 TK-44）。已停用的頻道要重新啟用後，下一輪才收檔。
- 轉錄（TK-35）：`GET /api/admin/transcriptions` 只讀列表（可依 `status`、`channel_id`、錄音 `started_at` 的 `from`／`to` 篩選，`page_size` ≤ 200，新的在前；不寫 audit）。`status` 只接受 `pending`、`processing`、`completed`、`failed`。`POST /api/admin/transcriptions/{id}/retry`（`processing` 回 409；其餘重置為 pending、`retry_count` 歸零）。`PATCH /api/admin/segments/{id}` 改句子並以換行重組 `full_text`，空字串回 400，時間戳不可改。`PATCH /api/admin/transcriptions/{id}` 只在沒有句子時改全文，否則 409。重試與修改寫 audit，summary 不存逐字稿全文，也不留歷程表。管理頁 `/admin/transcriptions` 預設列出失敗項目，重試與改句子用這份列表的 id。
- 保留天數（TK-36）：`GET`／`PUT /api/admin/settings/retention`。整數 1–365，預設 14（`settings.audio_retention_days`）。成功的 PUT 寫 `settings.retention.update`，summary 為 `{"from", "to"}`。
- 音訊清除（TK-39）：`radio-worker` 每天 03:00（Asia/Taipei）刪除 `started_at` 早於現在減保留天數、且 `audio_present` 的內部音訊，設 `audio_present=false`、`audio_purged_at`，逐字稿與匯入目錄原檔保留。每輪一筆 `recording.audio_purged`（actor=`system`）。手動：`python -m worker purge-once`。
- 匯入來源（TK-45）：`GET`／`PUT /api/admin/settings/import-source`。`settings.import_roots` 是 json 字串陣列，有非空值就蓋過 `IMPORT_ROOTS`；`settings.import_timezone` 是 json 字串，預設 `UTC`，只允許 `UTC` 與 `Asia/Taipei`，只影響 airband。舊版路徑仍固定台北時間。`IMPORT_ALLOWED_BASES`（冒號或逗號分隔，預設 `/audio`）限定可寫入的絕對路徑；路徑經 realpath 後必須落在某個基底上，而且當時要存在、可讀。否則 400，設定不變。成功的 PUT 寫 `settings.import_source.update`，不自動掃描、也不掛載。排程、`POST /api/admin/import-jobs` 與 `import-once` 都讀這組設定。可讀性以行程使用者檢查；api 與 worker 都是 `radio`。
- 匯入紀錄（TK-37）：`GET /api/admin/import-jobs?page=1&page_size=50`（`page_size` ≤ 200）。`POST /api/admin/import-jobs` 依上面的來源設定手動跑一輪（202）；已有 `running` 回 409。成功觸發寫 `import.manual_trigger`。
- 管理介面（TK-38）：`/admin` 桌面頁（頻道、轉錄、保留天數、匯入紀錄、操作紀錄），文案為繁體中文，時間顯示台北。頁面只呼叫同源 `/api/admin/*`（驗證仍由 Nginx basic auth 負責）。轉錄頁改句子時仍讀公開的逐字稿內容。公開河道頁不變。
- 監控（TK-41／TK-50／TK-56／TK-57）：`GET /api/health` 回 `version`、`db`、`disk_used_pct`、`queue.pending`／`failed`、`last_import_at`、`last_recording_at`、`open_alerts`。`version` 讀該版目錄的 `VERSION`（目前 `0.9.0`）；檔案不在或讀不到時為 `unknown`，health 仍回應。磁碟 ≥ 85% 或有未解除告警時 `status` 為 `warn`（仍 200）；DB 失敗為 503 `status=error`。`radio-worker` 每 10 分鐘查磁碟，每 5 分鐘查匯入目錄、太久沒有真實錄音與最近一次匯入失敗。管道與門檻見上面「告警」。管理頁「維運」可看未解除告警、轉錄 RTF 與是否跟得上，並送測試通知。變更摘要見根目錄 `CHANGELOG.md`。

### 營運指令（VM 上）

```bash
# 環境檔是 600 root，所以由 root 讀取後以 radio 身分執行：
sudo bash -c 'set -a; . /etc/radio-timeline/env; set +a; cd /opt/radio-timeline/current; runuser -u radio -- env DATABASE_URL="$DATABASE_URL" IMPORT_ROOTS="$IMPORT_ROOTS" STORAGE_ROOT="$STORAGE_ROOT" HF_HOME="$HF_HOME" .venv/bin/python -m worker import-once'
# 立刻清一輪過期音訊（每天 03:00 台北時間也會由 radio-worker 自動跑）：
sudo bash -c 'set -a; . /etc/radio-timeline/env; set +a; cd /opt/radio-timeline/current; runuser -u radio -- env DATABASE_URL="$DATABASE_URL" STORAGE_ROOT="$STORAGE_ROOT" .venv/bin/python -m worker purge-once'
# retry 同理：python -m worker retry <transcription_id> [--force]
curl -s localhost/api/health
journalctl -u radio-api -u radio-worker -u radio-web -f
```

`radio-api`、`radio-worker`、`radio-web` 的標準輸出都進 journald。磁碟 ≥ 85% 時 worker 每 10 分鐘寫一筆 warn，並送出 `disk.high`。備份或升級失敗會送 `backup.failed`、`upgrade.failed`；通知失敗不會改掉原本的結束碼。

### 磁碟估算

每日 MB ＝ Σ 頻道每日錄音秒數 × 位元率 kbps ÷ 8 ÷ 1000。所需空間約等於每日 MB × 保留天數，再加上資料庫與各份備份的大小。頻道上限約 30。指令見上面「量測」的 `capacity`。音檔還在時用檔案大小；已清除或不在磁碟上的，用可讀檔案的平均位元率估算。管理頁「保留天數」用同一組每日 MB，輸入天數時即時重算音訊總量與磁碟占比；推算占比 ≥ 85% 會以紅色標示。14 天保留約 70GB 只是規劃量級，不是實測值。正式環境建議預留 150GB 以上。目前測試 VM 只有 47GB／3.8GB RAM，僅供功能測試。

## 尚未決定（不要當成已完成）

1. 管理頁重試失敗轉錄：已完成。`GET /api/admin/transcriptions` 提供只讀列表，`/admin/transcriptions` 預設篩選失敗，重試與改句子使用列表裡的 id。
2. 【示範】通聯和真正清除的音訊都是 `audio_present=false`。前台因此同時顯示「此筆無錄音可播放」與「音訊已過期」，氣泡都是虛線。規格要兩種不同提示，但沒有第二個欄位可分。這次沒有加欄位，也沒有用預覽文字去猜。

## A 版驗收表（TK-42）

範圍是 T-001–T-032、T-036–T-045。T-033、T-034 屬後續打包／備份，不在本次。T-035 依產品決定取消。下表是 2026-11-10 在本開發環境重跑的結果，不是產品 VM 重開機紀錄。

本次指令：

```bash
uv run ruff check .                          # All checks passed
uv run pytest -q                             # 190 passed, 1 skipped（RT_SAMPLE_MP3 未設定，不屬於任一 T-xxx）
cd web && npm run lint && npx tsc --noEmit && npm run build
BASE=http://127.0.0.1:3100 node tests/e2e/<script>.mjs
```

| ID | 預期 | 結果 | 怎麼驗 |
|---|---|---|---|
| T-001 | 未登入可開首頁 | 通過 | `river_visual_smoke.mjs` 不帶帳密打開 `/` |
| T-002 | 初次載入最近 6 小時 | 通過 | `pytest api/tests/test_public_recordings.py::test_default_window_is_6h`；`filter_t006.mjs` 的「最近 6 小時」 |
| T-003 | 多頻道泳道依 sort_order | 通過 | `lanes_t003.mjs`（泳道高 100、氣泡高 26） |
| T-004 | 密集合併；放大後展開 | 通過 | `groups_t004.mjs`（合併與清單）；`zoom_t005.mjs`（放大後展開） |
| T-005 | 選區間／日期只留該範圍 | 通過 | `zoom_t005.mjs`（Shift＋拖曳）；`filter_t006.mjs`（日期） |
| T-006 | 只顯示選取的頻道 | 通過 | `filter_t006.mjs` |
| T-007 | 沒有搜尋 | 通過 | `filter_t006.mjs` |
| T-008 | 未完成顯示轉錄中、無逐字稿 | 通過 | `pytest api/tests/test_public_recordings.py::test_unfinished_has_transcription_false`；前台氣泡對 `has_transcription=false` 顯示「轉錄中」 |
| T-009 | 轉錄完成後輪詢出現 | 通過 | `poll_t009.mjs` |
| T-010 | 整段播放、點句不跳、播放中高亮 | 未執行 | `play_through_nginx.mjs` 需要 VM 上的 `REC_ID`，結束碼 2。本環境沒有那筆錄音 |
| T-011 | 410、文字可讀、提示過期 | 通過 | `expired_t011.mjs`；API：`api/tests/test_audio.py::test_404_and_410` |
| T-012 | 無下載入口；Content-Disposition inline | 通過 | `pytest api/tests/test_audio.py::test_full_200_headers`；`expired_t011.mjs` 檢查 `controlsList` 含 `nodownload` |
| T-013 | 新 MP3 下一輪匯入 | 通過 | `worker/tests/test_job.py::test_T013_new_file_next_round`、`worker/tests/test_ingest.py::test_T013_single_import`、`api/tests/test_admin_import_jobs.py::test_T013_manual_trigger_imports_new_mp3` |
| T-014 | 同檔重掃 skip | 通過 | `worker/tests/test_job.py::test_T014_rescan_skip`、`worker/tests/test_dedupe.py::test_T014_rescan_same_file_skip` |
| T-015 | 同內容不同路徑只更新路徑 | 通過 | `worker/tests/test_dedupe.py::test_T015_same_content_new_path_updates_source_path` |
| T-016 | 寫入中（<60 秒）本輪跳過 | 通過 | `worker/tests/test_scanner.py::test_T016_recent_mtime_skipped_this_round` |
| T-017 | 尚未建檔的有效頻道自動建立並於本輪匯入 | 通過 | `worker/tests/test_auto_channel.py::test_T017_missing_channel_is_created_and_imported` |
| T-018 | 損壞 MP3 為 INVALID_AUDIO | 通過 | `worker/tests/test_ingest.py::test_T018_corrupt_mp3` |
| T-019 | 失敗 1 次 → retry_wait，1 分鐘後 | 通過 | `worker/tests/test_retry.py::test_T019_T020_retry_schedule` |
| T-020 | 連續失敗 3 次 → failed | 通過 | 同上 |
| T-021 | 手動重試 failed → pending、audit | 通過 | `api/tests/test_admin_transcriptions.py::test_T021_retry_failed_resets_and_writes_audit`；`admin_ui.mjs`（列表預設失敗，單擊重試；已完成仍雙重確認） |
| T-022 | processing 中重試 409 | 通過 | `test_T022_processing_retry_409`；`admin_ui.mjs` |
| T-023 | 改句子、重組全文、edited_at、audit、無歷程 | 通過 | `test_T023_edit_segment_rebuilds_full_text_without_history`；`admin_ui.mjs` |
| T-024 | 空字串 400 | 通過 | `test_T024_empty_segment_text_400`；`admin_ui.mjs` |
| T-025 | 頻道 CRUD 與重複 key 409 | 通過 | `api/tests/test_admin_channels.py::test_crud_writes_audit_and_duplicate_key_409`；`admin_ui.mjs` |
| T-026 | 有錄音不可刪，409 | 通過 | `test_delete_channel_with_recordings_409`；`admin_ui.mjs` |
| T-027 | 保留天數 0／366／"a" → 400 | 通過 | `api/tests/test_admin_retention.py::test_T027_invalid_retention_400`；`admin_ui.mjs` |
| T-028 | 14→7 後清超過 7 天的音訊，逐字稿留著 | 通過 | `worker/tests/test_purge.py::test_T028_retention_7_purges_older_audio_keeps_transcript`；管理頁提示見 `admin_ui.mjs` |
| T-029 | 清單外 IP 存取 /admin → 403 | 通過（設定）／腳本未跑 | `api/tests/test_admin_access_files.py` 產生 allow／deny。`deploy/nginx/check_admin_access.sh` 需要 nginx，本環境沒有，未跑。畫面文案見 `admin_ui.mjs`（mock，不是真實公網） |
| T-030 | 清單內未驗證 → 401 | 通過（API 與畫面）／Nginx 腳本未跑 | `api/tests/test_admin_actor.py`（沒有 `X-Remote-User` → 401「未驗證」）；`admin_ui.mjs`。同上，臨時 Nginx 未跑 |
| T-031 | audit 依 action 篩選並分頁 | 通過 | `api/tests/test_audit_logs.py::test_list_filters_by_action_and_paginates`；`admin_ui.mjs` |
| T-032 | health：ok／≥85% warn／DB 斷 503 | 通過 | `api/tests/test_health.py`；每 10 分鐘 warn log 見 `worker/tests/test_monitor.py` |
| T-033 | backup → restore | N.A. | 後續 M7，不在 A 版本次範圍 |
| T-034 | upgrade 腳本先備份 | N.A. | 後續 M7，不在 A 版本次範圍 |
| T-035 | 手機 375px | N.A. | 產品決定取消（F-019／TK-31，2026-11-06），不算失敗 |
| T-036 | 檔名時間轉 UTC | 通過 | `worker/tests/test_parser.py::test_T036_parse_taipei_to_utc` |
| T-037 | `.part`／`.tmp` 忽略，改名後下輪匯入 | 通過 | `worker/tests/test_scanner.py::test_T037_part_tmp_other_ext_ignored_without_error`、`worker/tests/test_job.py::test_T037_part_renamed_next_round` |
| T-038 | 壞檔名 BAD_FILENAME | 通過 | `worker/tests/test_parser.py::test_T038_bad_filename` |
| T-039 | 壞時間 INVALID_TIMESTAMP | 通過 | `worker/tests/test_parser.py::test_T039_invalid_timestamp` |
| T-040 | 目錄日期不符仍依檔名匯入 | 通過 | `test_T040_R01_dir_date_mismatch_is_warning_only`、`worker/tests/test_job.py::test_T040_dir_mismatch_still_succeeded` |
| T-041 | 不必先在後台新增；掃描自動建立。停用後不收檔 | 通過 | `api/tests/test_admin_channels.py::test_T041_scan_imports_without_admin_create` |
| T-042 | 大寫代號對到小寫 channel_key | 通過 | `worker/tests/test_parser.py::test_T042_uppercase_key_lowered` |
| T-043 | 同頻道同時段不同內容不匯入 | 通過 | `worker/tests/test_dedupe.py::test_T043_R02_same_slot_different_content` |
| T-044 | 預設保留天數 14 | 通過 | `api/tests/test_admin_retention.py::test_T044_default_retention_is_14` |
| T-045 | VM 重開後服務自啟、health 200 | 未執行 | 此環境不是產品 VM，沒有 `sudo reboot`。三個 unit 都是 `WantedBy=multi-user.target`，`install.sh` 會 `systemctl enable` |

沒有本次執行中失敗的案例。未執行的是 T-010（要 VM 錄音）、T-045（要重開產品 VM），以及 T-029／T-030 的臨時 Nginx 腳本（本環境沒有 nginx）。
