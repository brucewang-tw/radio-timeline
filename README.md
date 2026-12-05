# radio-timeline

Self-hosted web app for browsing radio and airband recordings on a timeline, with automatic import, speech-to-text, and an admin console.

The public UI is a “radio river” of transmissions. You can filter by date and channel, zoom the viewport, play a recording, and read the transcript. When audio has been purged after the retention window, the transcript stays visible and the bubble is drawn dashed with an “audio expired” notice.

**Version 0.9.0 (M9).** Full operations, upgrade, backup, and acceptance notes are in Traditional Chinese: [README.zh-TW.md](README.zh-TW.md). Setup details also live in [`deploy/VM_SETUP.md`](deploy/VM_SETUP.md).

## Features

- Timeline UI with date/channel filters, zoom, interval selection, and polling
- Import worker that scans recording folders (airband and legacy path layouts), creates missing channels, and transcribes with faster-whisper
- Automatic retries, daily audio purge, and disk / queue health on `/api/health`
- Admin UI (CIDR allow-list plus HTTP basic auth): channels, transcriptions, import sources and jobs, retention, test-data purge, audit logs, and ops metrics
- Release tarball installer with upgrade-and-rollback, daily database backups, and restore
- Optional alerts over log, Telegram, email, or webhook

## Architecture

```mermaid
flowchart LR
  folders[Recording folders] --> worker[Worker: import and transcribe]
  worker --> db[(PostgreSQL)]
  worker --> store[Audio storage]
  api[FastAPI] --> db
  api --> store
  web[Next.js timeline and admin] --> api
  nginx[Nginx] --> web
  nginx --> api
```

- `api/` — FastAPI service
- `worker/` — import, transcription, purge, backup helpers, and metrics
- `web/` — Next.js + TypeScript frontend
- `migrations/` — Alembic schema
- `deploy/` — systemd units, Nginx config, install / upgrade / backup scripts

## Install

### Development

Requirements: Python 3.11+, [uv](https://docs.astral.sh/uv/), Node.js, PostgreSQL, and ffmpeg.

Copy [`.env.example`](.env.example) to a local env file that is **not** committed (for example `/etc/radio-timeline/env` on a server). Set `DATABASE_URL`, `STORAGE_ROOT`, `IMPORT_ROOTS`, and a strong admin password.

```bash
uv sync
uv run ruff check .
uv run alembic upgrade head
uv run python deploy/seed_channel.py
uv run python deploy/seed_demo.py    # optional demo transcripts, no audio

uv run uvicorn api.app.main:app --reload --port 8000
uv run python -m worker run
cd web && npm install && npm run dev
```

```bash
TEST_DATABASE_URL=postgresql+psycopg://ubuntu@/radio_timeline_test uv run pytest -q
cd web && npm run lint && npm run build
```

### Server install

```bash
bash deploy/build_release.sh
# dist/radio-timeline-0.9.0.tar.gz
sudo bash deploy/install.sh --mode test   # or --mode prod
```

`--mode prod` refuses weak admin passwords and open CIDRs such as `0.0.0.0/0`. Use the Traditional Chinese README for upgrades, backups, restore, TLS, and alerts.

Point end-to-end checks at a host through the `BASE` environment variable, for example `BASE=http://127.0.0.1`. Do not commit machine addresses.

## Security notes

- Secrets belong only in the server env file (mode 600). `.env`, `*.htpasswd`, private keys, and WireGuard configs are gitignored.
- Admin routes are limited to `ADMIN_ALLOW_CIDRS` (defaults to loopback plus private ranges) plus basic auth.
- Audio fixtures under `tests/fixtures/` and `deploy/stt-selftest.mp3` are **synthetic** (ffmpeg tones or espeak-ng). They are not live radio recordings. Keep real evaluation audio out of the repository (`EVAL_ROOT` is separate and is not served).

## Built with Grok

This project was designed and implemented with [Grok](https://grok.com) coding agents, including Grok Bot and Cursor agents: the API, worker, timeline UI, install and upgrade tooling, tests, and this public-release cleanup.

If you want the complete runbook, start at [README.zh-TW.md](README.zh-TW.md).

## License

MIT. See [LICENSE](LICENSE).
