# VM 安裝（TK-02／TK-23）

適用：Debian 13（trixie）最小安裝＋OpenSSH，需 sudo。預設只在內網使用。`TLS_MODE` 預設 `none`（HTTP）；`selfsigned` 與 `custom` 會把 80 轉到 443。測試 VM 維持 `TLS_MODE=none`。

| 項目 | 位置 |
|---|---|
| 程式碼 | `/opt/radio-timeline/current` → `releases/{VERSION}`（root 擁有，`.venv`、`web/.next` 在該版目錄） |
| 執行帳號 | `radio`（system user，nologin） |
| 環境檔 | `/etc/radio-timeline/env`（root，600；含 DB 密碼與管理密碼，首次安裝隨機產生，腳本不印出）。缺少的 `IMPORT_ALLOWED_BASES` 重跑時補上 `/audio`，不改既有值 |
| 管理 htpasswd | `/etc/nginx/radio-timeline.htpasswd`（640 root:www-data；install.sh 產生，不進 git） |
| 管理 allow | `/etc/nginx/snippets/radio-timeline-admin-allow.conf`（由 `ADMIN_ALLOW_CIDRS` 產生） |
| 匯入目錄 | 預設掃 `IMPORT_ROOTS`（沒有資料庫覆寫時）。舊版是 `/audio/YYYY/MM/DD/{channel_key}_{YYYYMMDD}_{HHMMSS}.mp3`（台北時間）。airband 是 `{根目錄}/{頻率目錄}/YYYY/MM/DD/{template}_{YYYYMMDD}_{HHMMSS}.mp3` |
| 內部儲存 | `STORAGE_ROOT=/var/lib/radio-timeline/audio`（755，`radio:radio`） |
| CER 樣本 | `EVAL_ROOT=/var/lib/radio-timeline/eval`（750，`radio:radio`）。不在 `STORAGE_ROOT` 底下，安裝與升級都會建立這個目錄，不刪裡面已有的檔案 |
| 模型 | `MODEL_DIR=/var/lib/radio-timeline/models`。`TRANSCRIBE_MODEL_PATH` 有值時優先於 `TRANSCRIBE_MODEL`。`HF_HOME` 仍是 `/var/lib/radio-timeline/hf` |
| 服務 | `radio-api`（uvicorn 127.0.0.1:8000）、`radio-worker`、`radio-web`（next start 127.0.0.1:3000）、Nginx :80 |
| Nginx | `deploy/nginx/radio-timeline.conf`：`/` → web、`/api/` → api（Range 透傳，免驗證）。`/admin` → web、`/api/admin` → api，兩者都要在 `ADMIN_ALLOW_CIDRS` 內並通過 htpasswd；通過後轉送 `X-Remote-User` |

## 安裝

有兩種方式。兩種都會把程式放到 `/opt/radio-timeline/releases/{VERSION}`，並讓 `current` 指向它。重跑不覆寫已有的 `ADMIN_PASSWORD`、資料庫密碼、htpasswd 與 `STORAGE_ROOT` 裡的檔案。已存在的環境檔鍵只補缺、不改值。

### 發行包

在開發機：

```bash
bash deploy/build_release.sh                  # dist/radio-timeline-0.9.0.tar.gz
bash deploy/build_release.sh --with-model     # 另產 radio-timeline-0.9.0-offline.tar.gz（含 models/faster-whisper-small/）
```

在 VM：

```bash
sudo mkdir -p /tmp/radio-release
sudo tar -xzf radio-timeline-0.9.0.tar.gz -C /tmp/radio-release
sudo bash /tmp/radio-release/radio-timeline-0.9.0/deploy/install.sh --mode test
```

`--mode prod` 不種示範資料。沒有帶 `--mode` 時，新環境的 `RADIO_MODE` 是 `test`。離線包裡若有模型，會複製到 `MODEL_DIR` 並在 `TRANSCRIBE_MODEL_PATH` 還是空的時候寫上路徑；沒有模型就依 `TRANSCRIBE_MODEL` 線上下載。兩者都拿不到，或模型損壞，安裝結束碼 4，不會印出 `install done`。裝好後會用 `deploy/stt-selftest.mp3`（合成短句「無線電時間軸語音測試」，不是真實通聯）做語音轉文字自檢，超過 120 秒或結果是空的也是結束碼 4。

### git archive 或既有扁平目錄

舊的測試機是把 git archive 解在 `/opt/radio-timeline` 再跑安裝，目錄下直接是 `api/`、`deploy/`，不是 `releases/`。這種目錄可以直接升級，不必先打包：

```bash
# 新機器：
sudo mkdir -p /opt/radio-timeline
# 開發機：git archive HEAD | ssh vm 'sudo tar x -C /opt/radio-timeline'
cd /opt/radio-timeline && sudo bash deploy/install.sh --mode test
```

已經裝過的機器同樣在來源目錄重跑。腳本會把程式收進 `releases/{VERSION}`。`current` 要等 unit 寫好、準備重啟時才指向新版。health 通過之後，沒有 `.git` 的扁平目錄才清掉舊的頂層檔案。有 `.git` 的 clone 保留工作樹。中途失敗會把 `current` 與 unit 還原，扁平目錄留著，並說明服務仍用舊版。資料庫、環境檔密碼、htpasswd、`STORAGE_ROOT` 都留著。`web/.next/radio-release` 與 `VERSION` 一致時沿用已建置前端，只在缺少 `next` 時補 `npm ci`；沒有這個標記（git archive）仍會建置前端。

`install.sh` 可重跑：安裝套件（含 apache2-utils）、建立 radio 帳號與目錄（含 `EVAL_ROOT`，750）、環境檔（已存在的鍵不覆寫；缺少的 `ADMIN_USER`／`ADMIN_PASSWORD`／`ADMIN_ALLOW_CIDRS`／`IMPORT_ALLOWED_BASES`／`RADIO_MODE`／`MODEL_DIR`／`TRANSCRIBE_MODEL_PATH`／`TRANSCRIBE_CONCURRENCY`／`TLS_MODE`／`TLS_CERT_PATH`／`TLS_KEY_PATH`／`TLS_DOMAIN`／`EVAL_ROOT`／`BACKUP_ROOT`／`BACKUP_KEEP`／`ALERT_CHANNELS` 與其餘告警鍵會補上，密碼不輪替、不印出）、PostgreSQL 帳號與資料庫（不刪既有庫）、`.venv`（`uv sync --frozen --no-dev --extra worker`，含 faster-whisper）、`alembic upgrade head`、`seed_channel.py`（`seed_demo.py` 只在 test）、模型、Nginx、安裝 unit 並重啟服務、等 `/api/health` 200、語音轉文字自檢。`radio-api` 與 `radio-worker` 都以 `radio` 執行。

已裝好的系統用 `sudo bash /opt/radio-timeline/current/deploy/upgrade.sh <tarball>`，不要覆蓋正在使用的 release。同版本會裝到 `releases/{VERSION}-{UTC 時間戳}`。升級前先備份。失敗會退回舊版與原 Alembic revision；退不回時服務停止，並提示 `restore.sh --from ... --force`。成功後最多保留 3 個 release（新版、升級前的 `current`，再依修改時間補滿）。升級會建立 `EVAL_ROOT`（與 install 相同的 750、`radio:radio`），不刪既有檔案。環境檔只補缺鍵。

`radio-backup.timer` 每日 04:00（Asia/Taipei）執行 `deploy/backup.sh`，備份到 `BACKUP_ROOT`（預設 `/var/backups/radio-timeline`），保留 `BACKUP_KEEP` 份（預設 14，允許 1–365）。每份目錄 `YYYYMMDDTHHMMSSZ` 含 `db.dump`、`transcripts.jsonl`、`config/`（環境檔與 htpasswd）、`manifest.json`。目錄 700、檔案 600。只刪該目錄裡這個格式的完整備份。音訊不備份。失敗結束碼非 0，並寫 `backup.failed`。

還原：`sudo bash deploy/restore.sh --from DIR [--with-config] [--force]`。先核對 SHA-256。資料庫已有頻道、錄音、逐字稿、句子、匯入工作或 audit 時要加 `--force`。通過後才停服務，先把現況 dump 到 `BACKUP_ROOT/.restore-safety-*`（不進輪替），再 drop／create、`pg_restore`、`alembic upgrade head`、`audio-reconcile --apply`、啟動並比對筆數。缺檔錄音標 `audio_present=false` 並寫一筆 `recording.audio_missing`。`--with-config` 才覆蓋環境檔與 htpasswd（600）。

告警管道由 `ALERT_CHANNELS` 決定，預設 `log`（必定啟用），可再加 `telegram`、`email`、`webhook`。telegram 要 `ALERT_TELEGRAM_BOT_TOKEN`、`ALERT_TELEGRAM_CHAT_ID`；email 要 `ALERT_SMTP_HOST`、`ALERT_SMTP_PORT`（預設 587）、`ALERT_SMTP_USER`、`ALERT_SMTP_PASSWORD`、`ALERT_EMAIL_TO`；webhook 要 `ALERT_WEBHOOK_URL`。值只放環境檔，不寫進這份文件。`ALERT_REPEAT_MINUTES` 預設 60，`STALE_IMPORT_MINUTES` 預設 120，`BACKLOG_ALERT_MINUTES` 預設 60。

量測（在 `current` 目錄、以 `radio` 讀取環境檔後執行）：

```bash
python -m worker bench
python -m worker bench --model small --samples DIR
python -m worker capacity
python -m worker capacity --days 14
python -m worker eval-cer
python -m worker eval-cer --model small --set DIR --json /tmp/cer.json
```

`capacity` 的 `--days` 預設 7，須為正整數。`eval-cer` 省略 `--set` 時用 `EVAL_ROOT`。正式 CER 樣本以 30 段起步；較少仍會算完並在標準錯誤提醒。

`--mode prod` 若管理密碼與帳號相同、少於 12 字、或在常見弱密碼清單，或 `ADMIN_ALLOW_CIDRS` 含 `0.0.0.0/0`、`::/0`，在切換 `current` 之前以結束碼 3 停止，不印出密碼。`--mode test` 只警告。沒有帶 `--mode` 時沿用環境檔。兩者都寫了但不一樣時，以結束碼 1 停止，不覆寫 `RADIO_MODE`。`TLS_MODE=none` 維持 HTTP。`selfsigned` 把自簽憑證放在 `TLS_CERT_PATH`／`TLS_KEY_PATH`（預設 `/etc/radio-timeline/tls/`，金鑰 600，已存在不覆寫）。`custom` 使用那兩個已存在的檔。`letsencrypt` 尚未支援。不是 `none` 時 80 轉 443，管理路徑在 443 仍要白名單與 htpasswd。測試 VM 維持 `TLS_MODE=none`。

管理端預設允許 `127.0.0.1`、`::1`、`192.168.0.0/16`、`10.0.0.0/8`、`172.16.0.0/12`（本機、家用網段、常見 VPN／WireGuard）。清單外 403，清單內未帶帳密 401。帳號預設 `admin`，密碼只在環境檔。測試 VM 的功能測試預設是 `admin`／`admin`，正式模式會拒絕這組。`GET /api/admin/whoami` 回 `{"actor":"<basic auth 使用者>"}`。驗收可跑 `bash deploy/nginx/check_admin_access.sh`（臨時 Nginx，不改系統站台）。

`IMPORT_ROOTS` 是逗號分隔的掃描根目錄，只有資料庫沒有非空 `settings.import_roots` 時才用。`IMPORT_ALLOWED_BASES` 用冒號或逗號分隔，預設 `/audio`，只限制管理頁可以改選的路徑。`settings.import_timezone` 預設 `UTC`（`UTC` 或 `Asia/Taipei`），只影響新的 airband；舊版路徑仍是台北時間。有非空的資料庫根目錄就蓋過環境變數。

實驗室的 `lab:/export` 就位後，用唯讀 NFS 掛到獨立路徑（例如 `/mnt/lab-export`），把該路徑加進允許基底，再到 `/admin/import-source` 改選。不要掛在測試 VM 既有的 `/audio` 上面。安裝腳本不會做這次掛載。

套件來源：全部 Debian 13 官方 apt（PostgreSQL 17、Nginx 1.26、ffmpeg 7.1、Python 3.13、Node.js 20.19／npm 9.2）；uv 以 pip 裝在 `.venv` 內。

## 資源
規劃：4 vCPU、8GB RAM、150GB 以上硬碟（14 天錄音約 70GB）。
目前測試 VM（192.168.100.183）只有 3.8GB RAM（另有 2.6GB swap）、47GB 硬碟：**只適合功能測試**，放不下 14 天錄音。轉錄並行固定 1、small 模型。這台已實跑：`upgrade.sh` 多次成功、`backup.sh`、`python -m worker capacity`（輸出樣本不足）、`python -m worker eval-cer`（1 段）。沒有開拋棄式 VM 做乾淨離線安裝、升級回退演練或從零還原。CER 真實樣本（O-10／O-11，30 段）還沒放入。狀態表見 [`ACCEPTANCE_M9.md`](ACCEPTANCE_M9.md)。
