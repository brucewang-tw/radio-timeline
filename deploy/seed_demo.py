"""DEMO 示範通聯（Bruce 2026-11-06 t35u：增加 DEMO 文字資料、不用聲音）。

- 四個頻道各數筆「明顯虛構」的繁體中文示範文字，內容皆以【示範】開頭，非真實事件。
- 無音訊：recordings.audio_present=false、不建 mp3；transcriptions.status=completed，
  worker 只撿 pending／retry_wait，不會去轉寫這些筆。
- 可重複執行：以穩定 content_hash（sha256("radio-timeline-demo:<key>")）與
  source_path 前綴 demo/ 辨識，ON CONFLICT 更新；每次以「現在」重置 started_at，
  讓預設「最近 6 小時」看得見。segments 每次刪除後重建。
- 需先跑 deploy/seed_channel.py（依 channel_key 找頻道；找不到的頻道略過）。
- 這些錄音 is_test=true。共用的預建頻道不是專屬測試頻道，不標 is_test。

用法：DATABASE_URL=... uv run python deploy/seed_demo.py
"""

import hashlib
import os
import sys
from datetime import UTC, datetime, timedelta

from sqlalchemy import create_engine, text

DEMO_PREFIX = "demo/"
ENGINE = "demo-text"

# (key, channel_key, 距今分鐘, 秒數, [句子...])
# 相隔 15～20 分鐘的筆在 6 小時視窗下會錯位到不同軌道；國道3號 n3-2／n3-3 相隔 3 分鐘，演示群組。
DEMO = [
    ("emg-1", "145mhz", 25, 18,
     ["【示範】這裡是示範台，測試緊急頻道收訊。", "收訊良好，示範結束。"]),
    ("emg-2", "145mhz", 45, 12, ["【示範】示範台回報，訊號清楚，五五。"]),
    ("emg-3", "145mhz", 140, 22,
     ["【示範】演練通報：假想地點有路樹倒塌。", "此為演練示範內容，非真實事件。"]),
    ("emg-4", "145mhz", 290, 15, ["【示範】緊急頻道例行測試，請各台保持守聽。"]),
    ("n1-1", "144880", 55, 20,
     ["【示範】國道1號示範路況：假想北上車流順暢。", "示範台報告完畢。"]),
    ("n1-2", "144880", 78, 14, ["【示範】收到，示範台南下也很順。"]),
    ("n1-3", "144880", 210, 25,
     ["【示範】假想路段有施工示範，請以實際路況為準。", "以上為示範文字。"]),
    ("n3-1", "144860", 80, 16, ["【示範】國道3號示範通聯，假想霧區請開燈。"]),
    ("n3-2", "144860", 175, 19, ["【示範】示範台測試，收得到請回覆。", "收到，示範收訊正常。"]),
    ("n3-3", "144860", 178, 11, ["【示範】回覆示範台，訊號四四。"]),
    ("club-1", "144680", 40, 21,
     ["【示範】小車俱樂部示範：假想週末車聚地點待定。", "示範內容，僅供畫面展示。"]),
    ("club-2", "144680", 120, 13, ["【示範】示範台問大家晚餐吃什麼，純屬虛構。"]),
    ("club-3", "144680", 245, 17, ["【示範】小車俱樂部例行點名示範，各台依序回報。"]),
]


def _hash(key: str) -> str:
    return hashlib.sha256(f"radio-timeline-demo:{key}".encode()).hexdigest()


UPSERT_REC = text(
    """
    INSERT INTO recordings (channel_id, source_type, source_path, file_size, file_mtime,
        content_hash, storage_key, started_at, ended_at, duration_ms, status, audio_present,
        is_test)
    VALUES (:channel_id, 'demo', :source_path, 0, :started_at, :content_hash, :storage_key,
        :started_at, :ended_at, :duration_ms, 'ready', false, true)
    ON CONFLICT (content_hash) DO UPDATE SET
        channel_id = EXCLUDED.channel_id, source_path = EXCLUDED.source_path,
        file_mtime = EXCLUDED.file_mtime, started_at = EXCLUDED.started_at,
        ended_at = EXCLUDED.ended_at, duration_ms = EXCLUDED.duration_ms,
        status = 'ready', audio_present = false, is_test = true, updated_at = now()
    RETURNING id
    """
)
UPSERT_TX = text(
    """
    INSERT INTO transcriptions (recording_id, status, full_text, language, engine, completed_at)
    VALUES (:rid, 'completed', :full_text, 'zh', :engine, now())
    ON CONFLICT (recording_id) DO UPDATE SET
        status = 'completed', full_text = EXCLUDED.full_text, language = 'zh',
        engine = EXCLUDED.engine, next_retry_at = NULL, last_error = NULL,
        completed_at = now(), updated_at = now()
    RETURNING id
    """
)
DEL_SEG = text("DELETE FROM transcription_segments WHERE transcription_id = :tid")
INS_SEG = text(
    """
    INSERT INTO transcription_segments (transcription_id, sequence, start_ms, end_ms, text)
    VALUES (:tid, :seq, :start_ms, :end_ms, :text)
    """
)


def main() -> int:
    url = os.environ.get("DATABASE_URL")
    if not url:
        print("DATABASE_URL is not set", file=sys.stderr)
        return 1
    now = datetime.now(UTC).replace(microsecond=0)
    engine = create_engine(url)
    n = 0
    with engine.begin() as conn:
        chans = dict(conn.execute(text("SELECT channel_key, id FROM channels")).all())
        for key, ck, ago_min, secs, sents in DEMO:
            cid = chans.get(ck)
            if cid is None:
                print(f"skip {key}: channel {ck} not found", file=sys.stderr)
                continue
            started = now - timedelta(minutes=ago_min)
            dur = secs * 1000
            rid = conn.execute(UPSERT_REC, {
                "channel_id": cid, "source_path": f"{DEMO_PREFIX}{key}",
                "content_hash": _hash(key), "storage_key": f"{DEMO_PREFIX}{key}.none",
                "started_at": started, "ended_at": started + timedelta(milliseconds=dur),
                "duration_ms": dur,
            }).scalar_one()
            tid = conn.execute(UPSERT_TX, {"rid": rid, "full_text": "".join(sents),
                                           "engine": ENGINE}).scalar_one()
            conn.execute(DEL_SEG, {"tid": tid})
            step = dur // len(sents)
            for i, s in enumerate(sents):
                conn.execute(INS_SEG, {"tid": tid, "seq": i, "start_ms": i * step,
                                       "end_ms": dur if i == len(sents) - 1 else (i + 1) * step,
                                       "text": s})
            n += 1
    engine.dispose()
    print(f"seeded {n} demo recordings (audio_present=false, transcription completed)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
