"""T-032：health 正常 ok；磁碟 ≥85% warn；DB 斷 503。T-067：version 與 VERSION 一致。"""
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, delete
from sqlalchemy.orm import Session

from api.app.db import get_session
from api.app.main import app
from api.app.models import AlertEvent, ImportJob, Recording, Transcription, TranscriptionSegment
from api.tests.factory import channel, recording

ROOT = Path(__file__).resolve().parents[2]

TIME_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")


def test_T032_ok_queue_and_last_import(client, db_session, monkeypatch):
    monkeypatch.setattr("api.app.routes.health.disk_used_pct", lambda: 42.1)
    db_session.execute(delete(TranscriptionSegment))
    db_session.execute(delete(Transcription))
    db_session.execute(delete(AlertEvent))
    ch = channel(db_session, key="hlt")
    recording(db_session, ch, ago=timedelta(hours=3), status="pending")
    recording(db_session, ch, ago=timedelta(hours=2), status="failed")
    recording(db_session, ch, ago=timedelta(hours=1), status="completed", text="完成的不計入 queue")
    db_session.add(ImportJob(
        trigger="schedule", status="succeeded", scan_roots=["/audio"],
        started_at=datetime(2099, 1, 1, 0, 0, tzinfo=UTC),
        finished_at=datetime(2099, 1, 1, 0, 5, 30, 123000, tzinfo=UTC),
    ))
    db_session.flush()
    r = client.get("/api/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok" and body["db"] == "ok"
    assert body["version"] == (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    assert body["disk_used_pct"] == 42.1
    assert body["queue"] == {"pending": 1, "failed": 1}
    assert body["last_import_at"] == "2099-01-01T00:05:30Z"
    assert TIME_RE.fullmatch(body["last_import_at"])
    assert body["open_alerts"] == 0
    assert body["last_recording_at"] is None or TIME_RE.fullmatch(body["last_recording_at"])


def test_T032_disk_at_least_85_warns(client, monkeypatch):
    monkeypatch.setattr("api.app.routes.health.disk_used_pct", lambda: 85.0)
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json()["status"] == "warn" and r.json()["db"] == "ok"
    assert r.json()["disk_used_pct"] == 85.0


def test_health_db_down_503(monkeypatch):
    monkeypatch.setattr("api.app.routes.health.disk_used_pct", lambda: 42.1)
    eng = create_engine("postgresql+psycopg://x:y@127.0.0.1:1/none",
                        connect_args={"connect_timeout": 1})

    def bad():
        with Session(eng) as s:
            yield s
    app.dependency_overrides[get_session] = bad
    try:
        r = TestClient(app).get("/api/health")
    finally:
        app.dependency_overrides.clear()
    assert r.status_code == 503
    body = r.json()
    assert body["status"] == "error" and body["db"] == "error"
    assert body["version"] == (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    assert body["disk_used_pct"] == 42.1
    assert body["queue"] is None and body["last_import_at"] is None
    assert body["last_recording_at"] is None and body["open_alerts"] is None


def test_T067_health_version_matches_version_file(client, monkeypatch):
    monkeypatch.setattr("api.app.routes.health.disk_used_pct", lambda: 42.1)
    expected = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json()["version"] == expected == "0.9.0"
    assert set(r.json()) == {
        "status", "version", "db", "disk_used_pct", "queue", "last_import_at",
        "last_recording_at", "open_alerts",
    }


def test_T067_missing_version_file_is_unknown(client, monkeypatch, tmp_path):
    monkeypatch.setattr("api.app.routes.health.disk_used_pct", lambda: 42.1)
    monkeypatch.setattr("api.app.routes.health._VERSION_FILE", tmp_path / "VERSION")
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json()["version"] == "unknown"


def test_T067_blank_version_file_is_unknown(client, monkeypatch, tmp_path):
    monkeypatch.setattr("api.app.routes.health.disk_used_pct", lambda: 42.1)
    path = tmp_path / "VERSION"
    path.write_text("  \n", encoding="utf-8")
    monkeypatch.setattr("api.app.routes.health._VERSION_FILE", path)
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json()["version"] == "unknown"


def test_health_last_recording_ignores_test_and_open_alert_warns(client, db_session, monkeypatch):
    monkeypatch.setattr("api.app.routes.health.disk_used_pct", lambda: 10.0)
    db_session.execute(delete(TranscriptionSegment))
    db_session.execute(delete(Transcription))
    db_session.execute(delete(Recording))
    db_session.execute(delete(AlertEvent))
    ch = channel(db_session, key="hlr")
    real, _ = recording(db_session, ch, ago=timedelta(hours=5), is_test=False)
    recording(db_session, ch, ago=timedelta(minutes=1), is_test=True)
    db_session.flush()
    body = client.get("/api/health").json()
    assert body["status"] == "ok"
    assert body["last_recording_at"] == real.started_at.strftime("%Y-%m-%dT%H:%M:%SZ")
    assert body["open_alerts"] == 0
    db_session.add(AlertEvent(
        alert_key="import.stale", level="warn", message="太久沒有新的真實錄音",
        first_at=datetime(2026, 1, 1, tzinfo=UTC),
    ))
    db_session.flush()
    warned = client.get("/api/health").json()
    assert warned["status"] == "warn"
    assert warned["open_alerts"] == 1
    assert warned["disk_used_pct"] == 10.0


def test_unknown_route_unified_error():
    r = TestClient(app).get("/api/nope")
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "NOT_FOUND"


def test_admin_not_exposed():
    """尚未實作的管理路由維持 404。whoami 見 test_admin_actor。"""
    assert TestClient(app).get("/api/admin/settings").status_code == 404
