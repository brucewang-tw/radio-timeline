# VM 安裝（TK-02／TK-23）

適用：Debian 13（trixie）最小安裝＋OpenSSH，需 sudo。首版只限內網，不開公網、不做 TLS。

| 項目 | 位置 |
|---|---|
| 程式碼 | `/opt/radio-timeline`（root 擁有，`.venv`、`web/.next` 在其下） |
| 執行帳號 | `radio`（system user，nologin） |
| 環境檔 | `/etc/radio-timeline/env`（root，600；含 DB 密碼與管理密碼，首次安裝隨機產生，腳本不印出）。缺少的 `IMPORT_ALLOWED_BASES` 重跑時補上 `/audio`，不改既有值 |
| 管理 htpasswd | `/etc/nginx/radio-timeline.htpasswd`（640 root:www-data；install.sh 產生，不進 git） |
| 管理 allow | `/etc/nginx/snippets/radio-timeline-admin-allow.conf`（由 `ADMIN_ALLOW_CIDRS` 產生） |
| 匯入目錄 | 預設掃 `IMPORT_ROOTS`（沒有資料庫覆寫時）。舊版是 `/audio/YYYY/MM/DD/{channel_key}_{YYYYMMDD}_{HHMMSS}.mp3`（台北時間）。airband 是 `{根目錄}/{頻率目錄}/YYYY/MM/DD/{template}_{YYYYMMDD}_{HHMMSS}.mp3` |
| 內部儲存 | `STORAGE_ROOT=/var/lib/radio-timeline/audio` |
| 模型快取 | `HF_HOME=/var/lib/radio-timeline/hf`（faster-whisper small） |
| 服務 | `radio-api`（uvicorn 127.0.0.1:8000）、`radio-worker`、`radio-web`（next start 127.0.0.1:3000）、Nginx :80 |
| Nginx | `deploy/nginx/radio-timeline.conf`：`/` → web、`/api/` → api（Range 透傳，免驗證）。`/admin` → web、`/api/admin` → api，兩者都要在 `ADMIN_ALLOW_CIDRS` 內並通過 htpasswd；通過後轉送 `X-Remote-User` |

## 安裝

```bash
# 取得程式碼（擇一）：
sudo git clone https://github.com/brucewang-tw/radio-timeline.git /opt/radio-timeline   # 私有倉庫需憑證，勿把 token 存在 VM
# 或在開發機：git archive HEAD | ssh vm 'sudo tar x -C /opt/radio-timeline'
cd /opt/radio-timeline && sudo bash deploy/install.sh
```

`install.sh` 可重跑：安裝套件（含 apache2-utils）、建立 radio 帳號與目錄、環境檔（已存在的鍵不覆寫；缺少的 `ADMIN_USER`／`ADMIN_PASSWORD`／`ADMIN_ALLOW_CIDRS`／`IMPORT_ALLOWED_BASES` 會補上，密碼不輪替、不印出）、PostgreSQL 帳號與資料庫、`.venv`（uv sync --extra worker）、`alembic upgrade head`、seed、預載 small 模型、`npm ci && npm run build`、產生 htpasswd 與 allow 清單、安裝 unit 與 Nginx 設定並重啟服務。`radio-api` 與 `radio-worker` 都以 `radio` 執行。

管理端預設允許 `127.0.0.1`、`::1`、`192.168.0.0/16`、`10.0.0.0/8`、`172.16.0.0/12`（本機、家用網段、常見 VPN／WireGuard）。清單外 403，清單內未帶帳密 401。帳號預設 `admin`，密碼只在環境檔。`GET /api/admin/whoami` 回 `{"actor":"<basic auth 使用者>"}`。驗收可跑 `bash deploy/nginx/check_admin_access.sh`（臨時 Nginx，不改系統站台）。

`IMPORT_ROOTS` 是逗號分隔的掃描根目錄，只有資料庫沒有非空 `settings.import_roots` 時才用。`IMPORT_ALLOWED_BASES` 用冒號或逗號分隔，預設 `/audio`，只限制管理頁可以改選的路徑。`settings.import_timezone` 預設 `UTC`（`UTC` 或 `Asia/Taipei`），只影響新的 airband；舊版路徑仍是台北時間。有非空的資料庫根目錄就蓋過環境變數。

實驗室的 `lab:/export` 就位後，用唯讀 NFS 掛到獨立路徑（例如 `/mnt/lab-export`），把該路徑加進允許基底，再到 `/admin/import-source` 改選。不要掛在測試 VM 既有的 `/audio` 上面。安裝腳本不會做這次掛載。

套件來源：全部 Debian 13 官方 apt（PostgreSQL 17、Nginx 1.26、ffmpeg 7.1、Python 3.13、Node.js 20.19／npm 9.2）；uv 以 pip 裝在 `.venv` 內。

## 資源
規劃：4 vCPU、8GB RAM、150GB 以上硬碟（14 天錄音約 70GB）。
目前測試 VM（192.168.100.183）只有 3.8GB RAM（另有 2.6GB swap）、47GB 硬碟：**只適合功能測試**，放不下 14 天錄音。轉錄並行固定 1、small 模型。
