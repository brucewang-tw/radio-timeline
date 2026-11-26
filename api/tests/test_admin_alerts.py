"""T-077：測試通知回各管道結果、寫 audit，且不含 token。"""

import json
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select

from api.app.models import AlertEvent, AuditLog
from api.app.timefmt import iso


def test_alerts_list_open_newest_first(client, db_session):
    db_session.execute(delete(AlertEvent))
    older = datetime(2026, 1, 1, tzinfo=UTC)
    newer = older + timedelta(hours=2)
    db_session.add(AlertEvent(
        alert_key="import.stale", level="warn", message="太久沒有新的真實錄音", first_at=older,
    ))
    db_session.add(AlertEvent(
        alert_key="disk.high", level="warn", message="磁碟使用率過高", first_at=newer,
        resolved_at=newer,
    ))
    db_session.flush()
    headers = {"X-Remote-User": "wang"}
    opened = client.get("/api/admin/alerts?status=open&page=1", headers=headers)
    assert opened.status_code == 200
    body = opened.json()
    assert body["total"] == 1
    assert body["items"][0]["alert_key"] == "import.stale"
    assert body["items"][0]["first_at"] == iso(older)
    assert "id" in body["items"][0]
    listed = client.get("/api/admin/alerts?status=all&page=1", headers=headers)
    assert [item["alert_key"] for item in listed.json()["items"]] == ["disk.high", "import.stale"]
    bad = client.get("/api/admin/alerts?status=nope", headers=headers)
    assert bad.status_code == 400


def test_T077_test_notification_audits_without_token(client, db_session, monkeypatch):
    token = "999111:TelegramSecretToken"
    monkeypatch.setenv("ALERT_TELEGRAM_BOT_TOKEN", token)

    class Ok:
        name = "log"

        def send(self, notice: str, body: dict) -> None:
            self.notice = notice

    class Boom:
        name = "telegram"

        def send(self, notice: str, body: dict) -> None:
            raise RuntimeError(f"unauthorized {token}")

    monkeypatch.setattr("api.app.routes.admin.alerts.load_channels", lambda: [Ok(), Boom()])
    response = client.post("/api/admin/alerts/test", headers={"X-Remote-User": "wang"})
    assert response.status_code == 202
    body = response.json()
    assert body["results"][0] == {"channel": "log", "ok": True}
    assert body["results"][1]["channel"] == "telegram"
    assert body["results"][1]["ok"] is False
    assert token not in response.text
    assert token not in body["results"][1]["error"]
    row = db_session.scalar(
        select(AuditLog).where(AuditLog.action == "alert.test").order_by(AuditLog.id.desc())
    )
    assert row is not None
    assert row.actor == "wang"
    assert row.summary["channels"] == ["log", "telegram"]
    assert row.summary["ok"] == [True, False]
    assert token not in json.dumps(row.summary, ensure_ascii=False)
