"""告警送出與去重（TK-56）。

log 必定啟用。telegram、email、webhook 由 ALERT_CHANNELS 決定。
任一管道失敗只記 log，不中斷其他管道，也不把 token 或密碼寫進 log。
"""

from __future__ import annotations

import json
import logging
import os
import re
import smtplib
import socket
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
from typing import Protocol
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from api.app.models import AlertEvent
from api.app.timefmt import iso

log = logging.getLogger("radio.alerts")
TAIPEI = ZoneInfo("Asia/Taipei")
_TOKEN_RE = re.compile(r"bot\d{6,}:[A-Za-z0-9_-]+")
_SECRET_ENV = (
    "ALERT_TELEGRAM_BOT_TOKEN",
    "ALERT_SMTP_PASSWORD",
    "ALERT_WEBHOOK_URL",
    "ADMIN_PASSWORD",
    "DATABASE_URL",
)


@dataclass(frozen=True)
class Outbound:
    alert_key: str
    level: str
    message: str
    resolved: bool
    occurred_at: datetime


@dataclass(frozen=True)
class Delivery:
    channel: str
    ok: bool
    error: str | None = None


class Channel(Protocol):
    name: str

    def send(self, notice: str, body: dict) -> None: ...


def redact(text: str) -> str:
    """拿掉環境裡的 token、密碼與連線字串。"""
    out = _TOKEN_RE.sub("bot***", text)
    for key in _SECRET_ENV:
        secret = os.environ.get(key, "")
        if secret:
            out = out.replace(secret, "***")
    return out


def env_int(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    return value if value > 0 else default


def repeat_minutes() -> int:
    return env_int("ALERT_REPEAT_MINUTES", 60)


def stale_minutes() -> int:
    return env_int("STALE_IMPORT_MINUTES", 120)


def format_notice(item: Outbound) -> str:
    host = socket.gethostname()
    stamp = item.occurred_at.astimezone(TAIPEI).strftime("%Y-%m-%d %H:%M:%S")
    state = "已解除" if item.resolved else "告警"
    return (
        f"{state}\n"
        f"主機：{host}\n"
        f"告警鍵：{item.alert_key}\n"
        f"說明：{item.message}\n"
        f"時間：{stamp}（Asia/Taipei）"
    )


def notice_body(item: Outbound) -> dict:
    return {
        "host": socket.gethostname(),
        "alert_key": item.alert_key,
        "level": item.level,
        "message": item.message,
        "resolved": item.resolved,
        "occurred_at": iso(item.occurred_at),
        "text": format_notice(item),
    }


def deliver(item: Outbound, channels: list[Channel]) -> list[Delivery]:
    notice = format_notice(item)
    body = notice_body(item)
    results: list[Delivery] = []
    for channel in channels:
        try:
            channel.send(notice, body)
        except Exception as exc:
            detail = redact(str(exc))[:200] or type(exc).__name__
            log.warning("alert channel %s failed: %s", channel.name, detail)
            results.append(Delivery(channel.name, False, detail))
        else:
            results.append(Delivery(channel.name, True))
    return results


def any_ok(results: list[Delivery]) -> bool:
    return any(item.ok for item in results)


def result_payload(results: list[Delivery]) -> list[dict]:
    out: list[dict] = []
    for item in results:
        row: dict = {"channel": item.channel, "ok": item.ok}
        if not item.ok and item.error:
            row["error"] = item.error
        out.append(row)
    return out


class LogChannel:
    name = "log"

    def send(self, notice: str, body: dict) -> None:
        if body.get("resolved"):
            log.info("%s", notice)
        else:
            log.warning("%s", notice)


class TelegramChannel:
    name = "telegram"

    def __init__(self, token: str, chat_id: str, opener=urlopen) -> None:
        self._token = token
        self._chat_id = chat_id
        self._opener = opener

    def send(self, notice: str, body: dict) -> None:
        if not self._token or not self._chat_id:
            raise RuntimeError("telegram 未設定")
        url = f"https://api.telegram.org/bot{self._token}/sendMessage"
        data = json.dumps({"chat_id": self._chat_id, "text": notice}).encode()
        req = Request(url, data=data, headers={"Content-Type": "application/json"})
        with self._opener(req, timeout=10) as resp:
            status = getattr(resp, "status", 200)
            if status >= 400:
                raise RuntimeError("telegram 回應失敗")


class EmailChannel:
    name = "email"

    def __init__(self, host: str, port: int, user: str, password: str, recipient: str) -> None:
        self._host = host
        self._port = port
        self._user = user
        self._password = password
        self._recipient = recipient

    def send(self, notice: str, body: dict) -> None:
        if not self._host or not self._recipient:
            raise RuntimeError("email 未設定")
        msg = EmailMessage()
        msg["Subject"] = f"無線電河道 {body.get('alert_key', '')}"
        msg["From"] = self._user or "radio-timeline@localhost"
        msg["To"] = self._recipient
        msg.set_content(notice)
        client = smtplib.SMTP_SSL if self._port == 465 else smtplib.SMTP
        with client(self._host, self._port, timeout=10) as smtp:
            if self._port != 465 and self._user:
                smtp.starttls()
            if self._user:
                smtp.login(self._user, self._password)
            smtp.send_message(msg)


class WebhookChannel:
    name = "webhook"

    def __init__(self, url: str, opener=urlopen) -> None:
        self._url = url
        self._opener = opener

    def send(self, notice: str, body: dict) -> None:
        if not self._url:
            raise RuntimeError("webhook 未設定")
        data = json.dumps(body, ensure_ascii=False).encode()
        req = Request(self._url, data=data, headers={"Content-Type": "application/json"})
        with self._opener(req, timeout=10) as resp:
            status = getattr(resp, "status", 200)
            if status >= 400:
                raise RuntimeError("webhook 回應失敗")


def load_channels() -> list[Channel]:
    raw = os.environ.get("ALERT_CHANNELS", "log")
    names: list[str] = []
    for part in raw.split(","):
        name = part.strip().lower()
        if name and name not in names:
            names.append(name)
    if "log" not in names:
        names.insert(0, "log")
    channels: list[Channel] = []
    for name in names:
        built = _build_channel(name)
        if built is None:
            log.warning("unknown alert channel skipped: %s", name)
            continue
        channels.append(built)
    return channels


def _build_channel(name: str) -> Channel | None:
    if name == "log":
        return LogChannel()
    if name == "telegram":
        return TelegramChannel(
            os.environ.get("ALERT_TELEGRAM_BOT_TOKEN", ""),
            os.environ.get("ALERT_TELEGRAM_CHAT_ID", ""),
        )
    if name == "email":
        return EmailChannel(
            os.environ.get("ALERT_SMTP_HOST", ""),
            env_int("ALERT_SMTP_PORT", 587),
            os.environ.get("ALERT_SMTP_USER", ""),
            os.environ.get("ALERT_SMTP_PASSWORD", ""),
            os.environ.get("ALERT_EMAIL_TO", ""),
        )
    if name == "webhook":
        return WebhookChannel(os.environ.get("ALERT_WEBHOOK_URL", ""))
    return None


def open_row(session: Session, key: str) -> AlertEvent | None:
    return session.scalar(
        select(AlertEvent).where(
            AlertEvent.alert_key == key,
            AlertEvent.resolved_at.is_(None),
        )
    )


def apply_alert(
    session: Session,
    *,
    key: str,
    active: bool,
    level: str,
    message: str,
    now: datetime,
    channels: list[Channel],
    repeat: int,
) -> str:
    """開啟、間隔重送，或恢復。恢復要至少一個管道成功才寫 resolved_at。"""
    row = open_row(session, key)
    if active:
        if row is None:
            row = AlertEvent(
                alert_key=key, level=level, message=message, first_at=now,
            )
            session.add(row)
            session.flush()
            if any_ok(_send(row, channels, now, resolved=False)):
                row.last_sent_at = now
            return "opened"
        row.level = level
        row.message = message
        due = row.last_sent_at is None or now - row.last_sent_at >= timedelta(minutes=repeat)
        if not due:
            return "suppressed"
        if any_ok(_send(row, channels, now, resolved=False)):
            row.last_sent_at = now
        return "repeated"
    if row is None:
        return "unchanged"
    if message:
        row.message = message
    if any_ok(_send(row, channels, now, resolved=True)):
        row.resolved_at = now
        row.last_sent_at = now
        return "resolved"
    return "resolve_failed"


def _send(
    row: AlertEvent, channels: list[Channel], now: datetime, *, resolved: bool,
) -> list[Delivery]:
    item = Outbound(
        alert_key=row.alert_key,
        level=row.level,
        message=row.message,
        resolved=resolved,
        occurred_at=now,
    )
    return deliver(item, channels)


def send_test(channels: list[Channel], now: datetime | None = None) -> list[dict]:
    moment = now or datetime.now(UTC)
    item = Outbound(
        alert_key="alert.test",
        level="warn",
        message="這是一則測試通知",
        resolved=False,
        occurred_at=moment,
    )
    return result_payload(deliver(item, channels))


def notify_failure(key: str, level: str, message: str) -> None:
    """給 backup／upgrade 用。通知失敗不得往外丟，也不改呼叫端的結束碼。"""
    now = datetime.now(UTC)
    channels = _channels_or_log()
    try:
        if os.environ.get("DATABASE_URL", "").strip():
            _with_session(
                lambda session: apply_alert(
                    session, key=key, active=True, level=level, message=message,
                    now=now, channels=channels, repeat=repeat_minutes(),
                )
            )
            return
    except Exception as exc:
        log.warning("alert notify failed: %s", type(exc).__name__)
    try:
        deliver(Outbound(key, level, message, False, now), channels)
    except Exception as exc:
        log.warning("alert notify failed: %s", type(exc).__name__)


def _channels_or_log() -> list[Channel]:
    try:
        return load_channels()
    except Exception as exc:
        log.warning("alert channels failed: %s", type(exc).__name__)
        return [LogChannel()]


def resolve_if_open(key: str, message: str) -> None:
    """恢復時送已解除。失敗不得往外丟。"""
    try:
        def _resolve(session: Session) -> None:
            row = open_row(session, key)
            if row is None:
                return
            apply_alert(
                session, key=key, active=False, level=row.level, message=message or row.message,
                now=datetime.now(UTC), channels=load_channels(), repeat=repeat_minutes(),
            )

        _with_session(_resolve)
    except Exception as exc:
        log.warning("alert resolve failed: %s", type(exc).__name__)


def _with_session(fn) -> None:
    url = os.environ.get("DATABASE_URL", "").strip()
    channels_only = url == ""
    if channels_only:
        return
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    engine = create_engine(url, pool_pre_ping=True, connect_args={"connect_timeout": 3})
    try:
        factory = sessionmaker(engine)
        with factory() as session:
            fn(session)
            session.commit()
    finally:
        engine.dispose()
