# VM 安裝（TK-02／TK-23）

適用：Debian 13（trixie）最小安裝＋OpenSSH，需 sudo。首版只限內網，不開公網、不做 TLS。

| 項目 | 位置 |
|---|---|
| 程式碼 | `/opt/radio-timeline`（root 擁有，`.venv`、`web/.next` 在其下） |
| 執行帳號 | `radio`（system user，nologin） |
| 環境檔 | `/etc/radio-timeline/env`（root，600；含 DB 密碼，首次安裝隨機產生） |
| 匯入目錄 | `/audio/YYYY/MM/DD/{channel_key}_{YYYYMMDD}_{HHMMSS}.mp3`（台北時間，本機磁碟，owner radio） |
| 內部儲存 | `STORAGE_ROOT=/var/lib/radio-timeline/audio` |
| 模型快取 | `HF_HOME=/var/lib/radio-timeline/hf`（faster-whisper small） |
| 服務 | `radio-api`（uvicorn 127.0.0.1:8000）、`radio-worker`、`radio-web`（next start 127.0.0.1:3000）、Nginx :80 |
| Nginx | `deploy/nginx/radio-timeline.conf`：`/` → web、`/api/` → api（Range 透傳）、`/admin`、`/api/admin` 回 403 |

## 安裝

```bash
# 取得程式碼（擇一）：
sudo git clone https://github.com/brucewang-tw/radio-timeline.git /opt/radio-timeline   # 私有倉庫需憑證，勿把 token 存在 VM
# 或在開發機：git archive HEAD | ssh vm 'sudo tar x -C /opt/radio-timeline'
cd /opt/radio-timeline && sudo bash deploy/install.sh
```

`install.sh` 可重跑：安裝套件、建立 radio 帳號與目錄、環境檔（已存在則不覆寫）、PostgreSQL 帳號與資料庫、`.venv`（uv sync --extra worker）、`alembic upgrade head`、seed 145mhz、預載 small 模型、`npm ci && npm run build`、安裝 unit 與 Nginx 設定並重啟服務。

套件來源：全部 Debian 13 官方 apt（PostgreSQL 17、Nginx 1.26、ffmpeg 7.1、Python 3.13、Node.js 20.19／npm 9.2）；uv 以 pip 裝在 `.venv` 內。

## 資源
規劃：4 vCPU、8GB RAM、150GB 以上硬碟（14 天錄音約 70GB）。
目前測試 VM（192.168.100.183）只有 3.8GB RAM（另有 2.6GB swap）、47GB 硬碟：**只適合功能測試**，放不下 14 天錄音。轉錄並行固定 1、small 模型。
