"""T-073～T-076：匯入目錄、太久沒錄音、重送間隔，以及單一管道失敗不中斷。"""

import logging
import os
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete

from api.app.alerts import Outbound, deliver, redact
from api.app.models import (
    AlertEvent,
    Channel,
    ImportJob,
    Recording,
    Transcription,
    TranscriptionSegment,
)
from api.tests.factory import channel, recording
from worker.alerts import run_checks
from worker.monitor import check_disk


class Sink:
    name = "log"

    def __init__(self) -> None:
        self.sent: list[str] = []

    def send(self, notice: str, body: dict) -> None:
        self.sent.append(notice)


def _reset(session) -> None:
    session.execute(delete(TranscriptionSegment))
    session.execute(delete(Transcription))
    session.execute(delete(Recording))
    session.execute(delete(ImportJob))
    session.execute(delete(AlertEvent))
    session.execute(delete(Channel))
    session.flush()


def _open(session, key: str):
    return session.query(AlertEvent).filter_by(alert_key=key, resolved_at=None)


def _run(session, sink, roots, now, **kwargs):
    run_checks(
        session, now=now, roots=roots, channels=[sink], stale_after=120, repeat=60, **kwargs,
    )


def test_T073_unreadable_root_opens_and_resolves(db_session, tmp_path):
    _reset(db_session)
    sink = Sink()
    missing = tmp_path / "lab-export"
    now = datetime(2026, 1, 1, tzinfo=UTC)
    root = str(missing)
    _run(db_session, sink, [root], now)
    row = db_session.query(AlertEvent).filter_by(alert_key=f"import.source_unreadable:{root}").one()
    assert row.level == "error"
    assert row.resolved_at is None
    assert "無法讀取" in row.message
    assert "告警" in sink.sent[0]
    assert "2026-01-01 08:00:00" in sink.sent[0]
    missing.mkdir()
    _run(db_session, sink, [root], now + timedelta(minutes=1))
    assert row.resolved_at is not None
    assert "已解除" in sink.sent[-1]


def test_T074_stale_uses_real_recordings_only(db_session, tmp_path):
    _reset(db_session)
    sink = Sink()
    root = tmp_path / "audio"
    root.mkdir()
    now = datetime(2026, 6, 1, 4, 0, tzinfo=UTC)
    ch = channel(db_session, key="stale", active=True)
    ch.created_at = now - timedelta(minutes=10)
    recording(db_session, ch, ago=timedelta(minutes=1), is_test=True)
    real, _ = recording(db_session, ch, ago=timedelta(minutes=30), is_test=False)
    real.started_at = now - timedelta(minutes=120)
    db_session.flush()
    _run(db_session, sink, [str(root)], now)
    assert _open(db_session, "import.stale").count() == 0

    real.started_at = now - timedelta(minutes=121)
    db_session.flush()
    _run(db_session, sink, [str(root)], now)
    open_row = _open(db_session, "import.stale").one()
    assert open_row.level == "warn"
    assert "真實錄音" in open_row.message

    fresh, _ = recording(db_session, ch, ago=timedelta(minutes=15), is_test=False)
    fresh.started_at = now - timedelta(minutes=5)
    db_session.flush()
    _run(db_session, sink, [str(root)], now + timedelta(minutes=1))
    assert open_row.resolved_at is not None
    assert "已解除" in sink.sent[-1]


def test_T074_no_real_recording_uses_channel_created_at(db_session, tmp_path):
    _reset(db_session)
    sink = Sink()
    root = tmp_path / "audio"
    root.mkdir()
    now = datetime(2026, 6, 1, tzinfo=UTC)
    ch = channel(db_session, key="empty", active=True)
    ch.created_at = now - timedelta(minutes=30)
    db_session.flush()
    _run(db_session, sink, [str(root)], now)
    assert _open(db_session, "import.stale").count() == 0

    ch.created_at = now - timedelta(minutes=121)
    db_session.flush()
    _run(db_session, sink, [str(root)], now)
    row = _open(db_session, "import.stale").one()
    assert "尚無真實錄音" in row.message

    ch.is_active = False
    db_session.flush()
    _run(db_session, sink, [str(root)], now + timedelta(minutes=1))
    assert row.resolved_at is not None


def test_import_job_failed_follows_latest_job(db_session, tmp_path):
    _reset(db_session)
    sink = Sink()
    root = tmp_path / "audio"
    root.mkdir()
    now = datetime(2026, 3, 1, tzinfo=UTC)
    channel(db_session, key="job", active=True)
    db_session.add(ImportJob(
        trigger="schedule", status="failed", scan_roots=[str(root)],
        started_at=now - timedelta(minutes=10), finished_at=now - timedelta(minutes=9),
    ))
    db_session.flush()
    _run(db_session, sink, [str(root)], now)
    row = _open(db_session, "import.job_failed").one()
    assert row.level == "error"
    db_session.add(ImportJob(
        trigger="schedule", status="succeeded", scan_roots=[str(root)],
        started_at=now - timedelta(minutes=1), finished_at=now,
    ))
    db_session.flush()
    _run(db_session, sink, [str(root)], now + timedelta(minutes=1))
    assert row.resolved_at is not None


def test_T075_repeat_respects_interval(db_session, tmp_path):
    _reset(db_session)
    sink = Sink()
    missing = str(tmp_path / "gone")
    now = datetime(2026, 4, 1, tzinfo=UTC)
    _run(db_session, sink, [missing], now)
    assert len(sink.sent) == 1
    _run(db_session, sink, [missing], now + timedelta(minutes=59))
    assert len(sink.sent) == 1
    _run(db_session, sink, [missing], now + timedelta(minutes=60))
    assert len(sink.sent) == 2


def test_T076_one_channel_failure_does_not_stop_others(monkeypatch, caplog):
    token = "123456:ABCDEFsecret"
    monkeypatch.setenv("ALERT_TELEGRAM_BOT_TOKEN", token)

    class Boom:
        name = "telegram"

        def send(self, notice: str, body: dict) -> None:
            raise RuntimeError(f"unauthorized {token}")

    sink = Sink()
    item = Outbound(
        alert_key="import.stale", level="warn", message="太久沒有新的真實錄音",
        resolved=False, occurred_at=datetime(2026, 1, 1, tzinfo=UTC),
    )
    with caplog.at_level(logging.WARNING, logger="radio.alerts"):
        results = deliver(item, [Boom(), sink])
    assert len(results) == 2
    assert results[0].ok is False and results[1].ok is True
    assert sink.sent
    assert token not in (results[0].error or "")
    assert token not in caplog.text
    assert token not in redact(f"see {token} and {os.environ['ALERT_TELEGRAM_BOT_TOKEN']}")


def test_disk_high_alerts_and_clears(db_session, monkeypatch):
    _reset(db_session)
    sink = Sink()
    monkeypatch.setattr("worker.alerts.load_channels", lambda: [sink])

    class Once:
        def __init__(self, session):
            self.session = session

        def __call__(self):
            return self

        def __enter__(self):
            return self.session

        def __exit__(self, *_args):
            return False

    factory = Once(db_session)
    monkeypatch.setattr("worker.monitor.disk_used_pct", lambda path=None: 91.2)
    assert check_disk(factory=factory) == 91.2
    row = _open(db_session, "disk.high").one()
    assert row.level == "warn"
    assert "91.2%" in row.message
    monkeypatch.setattr("worker.monitor.disk_used_pct", lambda path=None: 40.0)
    check_disk(factory=factory)
    assert row.resolved_at is not None
    assert "已解除" in sink.sent[-1]


def test_T079_backlog_opens_and_resolves(db_session, tmp_path):
    _reset(db_session)
    sink = Sink()
    root = tmp_path / "audio"
    root.mkdir()
    now = datetime(2026, 5, 1, tzinfo=UTC)
    ch = channel(db_session, key="backlog", active=True)
    _rec, pending = recording(db_session, ch, status="pending")
    pending.created_at = now - timedelta(minutes=60)
    db_session.flush()
    _run(db_session, sink, [str(root)], now, backlog_after=60)
    assert _open(db_session, "transcribe.backlog").count() == 0

    pending.created_at = now - timedelta(minutes=60, seconds=1)
    db_session.flush()
    _run(db_session, sink, [str(root)], now, backlog_after=60)
    row = _open(db_session, "transcribe.backlog").one()
    assert row.level == "warn"
    assert "待轉錄" in row.message

    pending.status = "completed"
    db_session.flush()
    _run(db_session, sink, [str(root)], now + timedelta(minutes=1), backlog_after=60)
    assert row.resolved_at is not None
    assert "已解除" in sink.sent[-1]
