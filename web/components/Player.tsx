"use client";

import {
  useCallback,
  useEffect,
  useRef,
  useState,
} from "react";
import { audioUrl, type Segment } from "../lib/api";

export type PlayerProps = {
  recordingId: string;
  segments: Segment[];
  /** 目前高亮的 segment id；null 表示未對上任何句。 */
  activeSegmentId: string | null;
  onActiveChange: (segmentId: string | null) => void;
};

/**
 * 整段播放器（F-006／TK-22；2026-11-05 需求變更）。
 * HTML5 Audio；controlsList=nodownload noplaybackrate；從開頭連續播到結束。
 * 依 currentTime 對應 segments 高亮目前句子；不提供點句 seek。
 */
export default function Player({
  recordingId,
  segments,
  activeSegmentId,
  onActiveChange,
}: PlayerProps) {
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const segmentsRef = useRef(segments);
  const onActiveChangeRef = useRef(onActiveChange);
  const activeRef = useRef<string | null>(activeSegmentId);
  const [expired, setExpired] = useState(false);

  useEffect(() => {
    segmentsRef.current = segments;
  }, [segments]);

  useEffect(() => {
    onActiveChangeRef.current = onActiveChange;
  }, [onActiveChange]);

  useEffect(() => {
    activeRef.current = activeSegmentId;
  }, [activeSegmentId]);

  const syncHighlight = useCallback(() => {
    const a = audioRef.current;
    if (!a) return;
    const ms = a.currentTime * 1000;
    const segs = segmentsRef.current;
    let match: string | null = null;
    for (const seg of segs) {
      if (ms >= seg.start_ms && ms < seg.end_ms) {
        match = seg.id;
        break;
      }
    }
    // 剛好落在句末邊界時，偏向前一句（end 含）或後一句皆可；採半開區間 [start, end)
    // 若播到最後一句 end 之後、尚未 ended，清除高亮。
    if (match !== activeRef.current) {
      activeRef.current = match;
      onActiveChangeRef.current(match);
    }
  }, []);

  // 先確認音訊是否已清除（410）。過期則不掛上 audio，句子仍由卡片顯示。
  useEffect(() => {
    let cancelled = false;
    setExpired(false);
    void fetch(audioUrl(recordingId), { method: "HEAD" })
      .then((res) => {
        if (!cancelled && res.status === 410) setExpired(true);
      })
      .catch(() => {
        /* 網路失敗仍交給 audio 元件 */
      });
    return () => {
      cancelled = true;
    };
  }, [recordingId]);

  // 切換錄音時載入音源，不自動播放
  useEffect(() => {
    const a = audioRef.current;
    if (!a || expired) return;
    a.pause();
    try {
      a.currentTime = 0;
    } catch {
      /* ignore */
    }
    a.setAttribute("data-recording-id", recordingId);
    a.src = audioUrl(recordingId);
    a.load();
    activeRef.current = null;
    onActiveChangeRef.current(null);
  }, [recordingId, expired]);

  useEffect(() => {
    const a = audioRef.current;
    if (!a) return;
    const onTime = () => syncHighlight();
    const onPlay = () => syncHighlight();
    const onSeeked = () => syncHighlight();
    const onEnded = () => {
      activeRef.current = null;
      onActiveChangeRef.current(null);
    };
    a.addEventListener("timeupdate", onTime);
    a.addEventListener("play", onPlay);
    a.addEventListener("seeked", onSeeked);
    a.addEventListener("ended", onEnded);
    return () => {
      a.removeEventListener("timeupdate", onTime);
      a.removeEventListener("play", onPlay);
      a.removeEventListener("seeked", onSeeked);
      a.removeEventListener("ended", onEnded);
    };
  }, [syncHighlight, expired, recordingId]);

  if (expired) {
    return (
      <p className="meta audio-expired" data-testid="audio-expired">
        音訊已過期
      </p>
    );
  }

  return (
    <div className="player" data-testid="player">
      <audio
        ref={audioRef}
        controls
        controlsList="nodownload noplaybackrate"
        preload="metadata"
        data-testid="audio-element"
      >
        您的瀏覽器不支援音訊播放。
      </audio>
      <p className="meta" data-testid="player-hint">
        {activeSegmentId
          ? "播放中：目前句子會高亮，音訊會一次播到完"
          : "使用上方播放器整段播放；逐字稿句子不可點擊播放"}
      </p>
    </div>
  );
}
