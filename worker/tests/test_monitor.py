"""TK-41：磁碟 ≥ 85% 寫 warn；排程每 10 分鐘。"""

import logging

from worker.monitor import check_disk


def test_disk_below_threshold_is_quiet(monkeypatch, caplog):
    monkeypatch.setattr("worker.monitor.disk_used_pct", lambda path=None: 42.1)
    with caplog.at_level(logging.WARNING, logger="radio.worker.monitor"):
        assert check_disk() == 42.1
    assert "disk usage" not in caplog.text


def test_disk_at_85_logs_warning(monkeypatch, caplog):
    monkeypatch.setattr("worker.monitor.disk_used_pct", lambda path=None: 85.0)
    with caplog.at_level(logging.WARNING, logger="radio.worker.monitor"):
        assert check_disk("/var/lib/radio-timeline/audio") == 85.0
    assert "85.0%" in caplog.text
    assert "85%" in caplog.text


def test_disk_check_every_10_minutes():
    from worker.config import WorkerSettings
    from worker.scheduler import build_scheduler

    sched = build_scheduler(WorkerSettings(
        "postgresql+psycopg://x@localhost/x", ["/audio"], "/tmp/radio-store",
    ))
    job = sched.get_job("disk")
    assert job.trigger.interval.total_seconds() == 600
    assert job.max_instances == 1 and job.coalesce
    assert sched.get_job("import") and sched.get_job("transcribe") and sched.get_job("purge")
    alerts = sched.get_job("alerts")
    assert alerts.trigger.interval.total_seconds() == 300
    assert alerts.max_instances == 1 and alerts.coalesce
