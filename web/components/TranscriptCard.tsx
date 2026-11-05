"use client";

import { useEffect, useState } from "react";
import {
  fetchTranscription,
  type Recording,
  type Segment,
  type Transcription,
} from "../lib/api";
import { formatTaipei } from "../lib/time";

export type TranscriptCardProps = {
  recording: Recording | null;
  /** 播放中的句子（TK-22）；僅高亮，不可點擊播放。 */
  activeSegmentId?: string | null;
  /** 逐字稿載入完成時回傳 segments（供播放器高亮對應）。 */
  onSegmentsLoaded?: (segments: Segment[]) => void;
};

type LoadState =
  | { kind: "idle" }
  | { kind: "loading" }
  | { kind: "ready"; data: Transcription }
  | { kind: "empty"; data: Transcription }
  | { kind: "unavailable" }
  | { kind: "error"; message: string };

/**
 * 逐字稿卡片（F-005／TK-21；2026-11-05：句子不可點擊播放）。
 * 僅在錄音已轉錄（has_transcription）時載入並顯示句子；未完成不顯示逐字稿。
 * 空白結果顯示「無可辨識語音」。播放中句子高亮由 activeSegmentId 驅動。
 */
export default function TranscriptCard({
  recording,
  activeSegmentId = null,
  onSegmentsLoaded,
}: TranscriptCardProps) {
  const [state, setState] = useState<LoadState>({ kind: "idle" });

  useEffect(() => {
    if (!recording) {
      setState({ kind: "idle" });
      onSegmentsLoaded?.([]);
      return;
    }
    if (!recording.has_transcription) {
      setState({ kind: "unavailable" });
      onSegmentsLoaded?.([]);
      return;
    }
    let cancelled = false;
    setState({ kind: "loading" });
    void fetchTranscription(recording.id)
      .then((data) => {
        if (cancelled) return;
        const empty =
          (data.segments?.length ?? 0) === 0 &&
          !(data.full_text && data.full_text.trim());
        setState(empty ? { kind: "empty", data } : { kind: "ready", data });
        const segs = [...(data.segments ?? [])].sort(
          (a, b) => a.sequence - b.sequence,
        );
        onSegmentsLoaded?.(segs);
      })
      .catch((e: unknown) => {
        if (cancelled) return;
        const msg = e instanceof Error ? e.message : "載入失敗";
        if (/\b404\b/.test(msg)) {
          setState({ kind: "unavailable" });
        } else {
          setState({ kind: "error", message: msg });
        }
        onSegmentsLoaded?.([]);
      });
    return () => {
      cancelled = true;
    };
  }, [recording, onSegmentsLoaded]);

  if (!recording) {
    return (
      <aside className="transcript-card" data-testid="transcript-card" data-state="idle">
        <h2>逐字稿</h2>
        <p className="meta">點選時間軸上的通聯區塊以查看逐字稿</p>
      </aside>
    );
  }

  const header = (
    <header className="transcript-header">
      <h2>逐字稿</h2>
      <p className="meta" data-testid="transcript-meta">
        {formatTaipei(recording.started_at)}
        {" · "}
        {Math.round(recording.duration_ms / 1000)} 秒
      </p>
    </header>
  );

  if (state.kind === "unavailable") {
    return (
      <aside
        className="transcript-card"
        data-testid="transcript-card"
        data-state="unavailable"
      >
        {header}
        <p className="meta" data-testid="transcript-pending">
          轉錄中，尚無逐字稿
        </p>
      </aside>
    );
  }

  if (state.kind === "loading" || state.kind === "idle") {
    return (
      <aside
        className="transcript-card"
        data-testid="transcript-card"
        data-state="loading"
      >
        {header}
        <p className="meta">載入逐字稿…</p>
      </aside>
    );
  }

  if (state.kind === "error") {
    return (
      <aside
        className="transcript-card"
        data-testid="transcript-card"
        data-state="error"
      >
        {header}
        <p className="error">載入失敗：{state.message}</p>
      </aside>
    );
  }

  if (state.kind === "empty") {
    return (
      <aside
        className="transcript-card"
        data-testid="transcript-card"
        data-state="empty"
      >
        {header}
        <p className="empty" data-testid="transcript-empty">
          無可辨識語音
        </p>
      </aside>
    );
  }

  const segments = [...state.data.segments].sort(
    (a, b) => a.sequence - b.sequence,
  );

  return (
    <aside
      className="transcript-card"
      data-testid="transcript-card"
      data-state="ready"
    >
      {header}
      <ol className="segments" data-testid="transcript-segments">
        {segments.map((seg) => {
          const active = seg.id === activeSegmentId;
          return (
            <li key={seg.id}>
              <div
                className={`segment${active ? " active" : ""}`}
                data-testid={`segment-${seg.sequence}`}
                data-segment-id={seg.id}
                data-start-ms={seg.start_ms}
                data-end-ms={seg.end_ms}
              >
                <span className="seg-time" aria-hidden="true">
                  {(seg.start_ms / 1000).toFixed(1)}s
                </span>
                <span className="seg-text">{seg.text}</span>
              </div>
            </li>
          );
        })}
      </ol>
    </aside>
  );
}
