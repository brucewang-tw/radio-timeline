"""TK-18：GET/HEAD /api/recordings/{id}/audio，Range 串流（Spec 7.1）。"""
import os
import uuid
from datetime import timedelta

import pytest

from api.tests.factory import channel, recording

DATA = bytes(range(256)) * 4  # 1024 bytes


@pytest.fixture
def stored(client, db_session, tmp_path, monkeypatch):
    root = tmp_path / "storage"
    monkeypatch.setenv("STORAGE_ROOT", str(root))
    ch = channel(db_session)
    r, _ = recording(db_session, ch)
    p = root / r.storage_key
    p.parent.mkdir(parents=True)
    p.write_bytes(DATA)
    return r, ch, root


def test_full_200_headers(client, stored):
    r, _, _ = stored
    res = client.get(f"/api/recordings/{r.id}/audio")
    assert res.status_code == 200 and res.content == DATA
    assert res.headers["content-type"] == "audio/mpeg"
    assert res.headers["content-disposition"] == "inline"
    assert res.headers["accept-ranges"] == "bytes"
    assert res.headers["content-length"] == "1024"
    assert "attachment" not in res.headers["content-disposition"]


def test_head(client, stored):  # T-012 API 面
    r, _, _ = stored
    res = client.head(f"/api/recordings/{r.id}/audio")
    assert res.status_code == 200 and res.content == b""
    assert res.headers["content-length"] == "1024"
    assert res.headers["content-type"] == "audio/mpeg"
    res = client.head(f"/api/recordings/{r.id}/audio", headers={"Range": "bytes=0-99"})
    assert res.status_code == 206 and res.headers["content-range"] == "bytes 0-99/1024"


@pytest.mark.parametrize("hdr,start,end", [
    ("bytes=0-99", 0, 99), ("bytes=1000-", 1000, 1023), ("bytes=-24", 1000, 1023),
    ("bytes=1000-5000", 1000, 1023), ("bytes=-5000", 0, 1023), ("bytes=5-5", 5, 5)])
def test_range_206(client, stored, hdr, start, end):
    r, _, _ = stored
    res = client.get(f"/api/recordings/{r.id}/audio", headers={"Range": hdr})
    assert res.status_code == 206
    assert res.content == DATA[start:end + 1]
    assert res.headers["content-range"] == f"bytes {start}-{end}/1024"
    assert res.headers["content-length"] == str(end - start + 1)
    assert res.headers["content-type"] == "audio/mpeg"


@pytest.mark.parametrize("hdr", ["bytes=1024-", "bytes=2000-3000", "bytes=50-10", "bytes=-0",
                                 "bytes=-", "items=0-1", "bytes=abc", "bytes=0-1,5-6"])
def test_range_416(client, stored, hdr):
    r, _, _ = stored
    res = client.get(f"/api/recordings/{r.id}/audio", headers={"Range": hdr})
    assert res.status_code == 416
    assert res.json()["error"]["code"] == "RANGE_NOT_SATISFIABLE"
    assert res.headers["content-range"] == "bytes */1024"


def test_404_and_410(client, db_session, stored):
    r, ch, _ = stored
    assert client.get(f"/api/recordings/{uuid.uuid4()}/audio").status_code == 404
    assert client.get("/api/recordings/xyz/audio").status_code == 404
    gone, _ = recording(db_session, ch, ago=timedelta(hours=2), audio_present=False)
    res = client.get(f"/api/recordings/{gone.id}/audio")
    assert res.status_code == 410 and res.json()["error"]["code"] == "AUDIO_EXPIRED"
    missing, _ = recording(db_session, ch, ago=timedelta(hours=3))  # DB 有、檔案不在
    res = client.get(f"/api/recordings/{missing.id}/audio")
    assert res.status_code == 404 and "storage" not in res.text


def test_path_traversal_blocked(client, db_session, stored, tmp_path):
    _, ch, root = stored
    secret = tmp_path / "secret.mp3"
    secret.write_bytes(b"TOPSECRET")
    for key in ("../secret.mp3", str(secret), "a/../../secret.mp3"):
        r, _ = recording(db_session, ch, ago=timedelta(minutes=10 + len(key)), storage_key=key)
        res = client.get(f"/api/recordings/{r.id}/audio")
        assert res.status_code == 404, key
        assert b"TOPSECRET" not in res.content and str(tmp_path) not in res.text
    # URL 層級穿越
    for url in ("/api/recordings/../../etc/passwd/audio",
                "/api/recordings/%2e%2e%2f%2e%2e%2fetc%2fpasswd/audio"):
        res = client.get(url)
        assert res.status_code == 404 and b"root:" not in res.content


def test_symlink_escape_blocked(client, db_session, stored, tmp_path):
    _, ch, root = stored
    secret = tmp_path / "outside.mp3"
    secret.write_bytes(b"OUTSIDE")
    r, _ = recording(db_session, ch, ago=timedelta(hours=4))
    link = root / r.storage_key
    link.parent.mkdir(parents=True, exist_ok=True)
    os.symlink(secret, link)
    res = client.get(f"/api/recordings/{r.id}/audio")
    assert res.status_code == 404 and b"OUTSIDE" not in res.content
