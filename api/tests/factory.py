"""測試資料工廠（真 PostgreSQL session）。"""
import hashlib
import uuid
from datetime import UTC, datetime, timedelta

from api.app.models import Channel, Recording, Transcription, TranscriptionSegment


def channel(s, key="tst", active=True, sort=0, is_test=False):
    c = Channel(channel_key=key, name=f"頻道{key}", frequency_mhz=145, is_active=active,
                sort_order=sort, is_test=is_test)
    s.add(c)
    s.flush()
    return c


def recording(s, ch, ago=timedelta(hours=1), dur_ms=8000, status="pending", text=None,
              segments=(), storage_key=None, audio_present=True, last_error=None, is_test=False,
              source_path=None):
    started = datetime.now(UTC).replace(microsecond=0) - ago
    rid = uuid.uuid4()
    r = Recording(id=rid, channel_id=ch.id,
                  source_path=source_path or f"/audio/secret/{rid}.mp3",
                  file_size=1, file_mtime=started,
                  content_hash=hashlib.sha256(rid.bytes).hexdigest(),
                  storage_key=storage_key or f"{ch.id}/{rid}.mp3", started_at=started,
                  ended_at=started + timedelta(milliseconds=dur_ms), duration_ms=dur_ms,
                  status="ready" if status == "completed" else "imported",
                  audio_present=audio_present, is_test=is_test)
    s.add(r)
    s.flush()
    t = Transcription(recording_id=r.id, status=status, full_text=text, last_error=last_error,
                      language="zh" if status == "completed" else None,
                      engine="faster-whisper:small" if status == "completed" else None)
    s.add(t)
    s.flush()
    for i, (a, b, txt) in enumerate(segments):
        s.add(TranscriptionSegment(transcription_id=t.id, sequence=i, start_ms=a, end_ms=b,
                                   text=txt))
    s.flush()
    return r, t
