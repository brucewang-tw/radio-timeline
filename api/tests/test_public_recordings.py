"""TK-16 合約測試：GET /api/channels、GET /api/recordings（真 PostgreSQL）。"""
from datetime import datetime, timedelta

from api.tests.factory import channel, recording

FORBIDDEN = {"source_path", "storage_key", "content_hash", "last_error", "status",
             "file_size", "file_mtime", "import_job_id", "retry_count", "full_text", "is_test"}


def _clear_channels(s):
    from sqlalchemy import update

    from api.app.models import Channel
    s.execute(update(Channel).values(is_active=False))  # rollback 會還原


def test_channels_only_active(client, db_session):
    _clear_channels(db_session)
    a = channel(db_session, "aaa", sort=2)
    channel(db_session, "off", active=False)
    b = channel(db_session, "bbb", sort=1)
    r = client.get("/api/channels")
    assert r.status_code == 200
    items = r.json()["items"]
    assert [i["channel_key"] for i in items] == ["bbb", "aaa"]
    assert set(items[0]) == {"id", "channel_key", "name", "frequency_mhz", "sort_order"}
    assert items[0]["id"] == str(b.id) and items[1]["id"] == str(a.id)
    assert items[0]["frequency_mhz"] == 145.0


def test_default_window_is_6h(client, db_session):  # T-002 資料面
    ch = channel(db_session)
    inside, _ = recording(db_session, ch, ago=timedelta(hours=5))
    recording(db_session, ch, ago=timedelta(hours=7))
    r = client.get("/api/recordings", params={"channel_ids": str(ch.id)})
    assert r.status_code == 200
    b = r.json()
    f = datetime.fromisoformat(b["from"].replace("Z", "+00:00"))
    t = datetime.fromisoformat(b["to"].replace("Z", "+00:00"))
    assert t - f == timedelta(hours=6) and b["to"].endswith("Z")
    assert [i["id"] for i in b["items"]] == [str(inside.id)]


def test_unfinished_has_transcription_false(client, db_session):  # T-008 資料面
    ch = channel(db_session)
    done, _ = recording(db_session, ch, ago=timedelta(hours=2), status="completed",
                        text="塔臺你好，\n這裡是緊急頻道。")
    for n, st in enumerate(("pending", "processing", "retry_wait", "failed")):
        recording(db_session, ch, ago=timedelta(hours=1, minutes=-n), status=st, text="不可外洩",
                  last_error="boom /secret/path")
    r = client.get("/api/recordings", params={"channel_ids": str(ch.id)})
    items = r.json()["items"]
    assert len(items) == 5  # 未完成錄音也要回傳
    first = items[0]
    assert first["id"] == str(done.id) and first["has_transcription"] is True
    assert first["preview"] == "塔臺你好， 這裡是緊急頻道。"
    for i in items[1:]:
        assert i["has_transcription"] is False and i["preview"] is None
    body = r.text
    assert "不可外洩" not in body and "/secret" not in body and "boom" not in body
    for i in items:
        assert not FORBIDDEN & set(i)
        assert set(i) == {"id", "channel_id", "started_at", "ended_at", "duration_ms",
                          "audio_present", "has_transcription", "preview"}


def test_span_over_7_days_400(client):
    r = client.get("/api/recordings", params={"from": "2026-11-01T00:00:00Z",
                                              "to": "2026-11-09T00:00:00Z"})
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "VALIDATION_ERROR"


def test_exact_7_days_ok(client):
    r = client.get("/api/recordings", params={"from": "2026-11-01T00:00:00Z",
                                              "to": "2026-11-08T00:00:00Z"})
    assert r.status_code == 200


def test_explicit_range_and_offset(client, db_session):
    ch = channel(db_session)
    rec, _ = recording(db_session, ch, ago=timedelta(days=2))
    s = rec.started_at
    r = client.get("/api/recordings", params={
        "from": (s - timedelta(minutes=1)).isoformat(),
        "to": (s + timedelta(minutes=1)).astimezone().isoformat(),  # 非 UTC offset
        "channel_ids": str(ch.id)})
    assert r.status_code == 200
    assert [i["id"] for i in r.json()["items"]] == [str(rec.id)]


def test_bad_params_400(client):
    for p in ({"from": "yesterday"}, {"to": "2026-11-04T00:00:00"},  # 無時區
              {"from": "2026-11-04T05:00:00Z", "to": "2026-11-04T04:00:00Z"},
              {"channel_ids": "not-a-uuid"}, {"channel_ids": ","}):
        r = client.get("/api/recordings", params=p)
        assert r.status_code == 400, p
        assert r.json()["error"]["code"] == "VALIDATION_ERROR"


def test_channel_filter_and_inactive_hidden(client, db_session):
    a, b = channel(db_session, "aaa"), channel(db_session, "bbb")
    off = channel(db_session, "off", active=False)
    ra, _ = recording(db_session, a)
    rb, _ = recording(db_session, b, ago=timedelta(minutes=30))
    recording(db_session, off, ago=timedelta(minutes=20))
    r = client.get("/api/recordings", params={"channel_ids": f"{a.id},{b.id},{off.id}"})
    assert [i["id"] for i in r.json()["items"]] == [str(ra.id), str(rb.id)]
    r = client.get("/api/recordings", params={"channel_ids": str(b.id)})
    assert [i["id"] for i in r.json()["items"]] == [str(rb.id)]


def test_time_fields_have_no_fractional_seconds(client, db_session):  # 結束時間格式統一
    import re
    pat = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
    ch = channel(db_session)
    rec, _ = recording(db_session, ch, ago=timedelta(hours=1), dur_ms=8616)  # ended_at 帶 .616
    assert rec.ended_at.microsecond == 616000
    r = client.get("/api/recordings", params={"channel_ids": str(ch.id)})
    b = r.json()
    assert pat.match(b["from"]) and pat.match(b["to"])
    it = b["items"][0]
    assert pat.match(it["started_at"]) and pat.match(it["ended_at"])
    assert it["ended_at"] == rec.ended_at.replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")


def test_iso_helper_truncates():
    from datetime import UTC, timezone

    from api.app.timefmt import iso
    assert iso(datetime(2026, 11, 5, 20, 49, 30, 616000,
                        tzinfo=timezone(timedelta(hours=8)))) == "2026-11-05T12:49:30Z"
    assert iso(datetime(2026, 11, 5, 12, 0, tzinfo=UTC)) == "2026-11-05T12:00:00Z"
    assert iso(None) is None
