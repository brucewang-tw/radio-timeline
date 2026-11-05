"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import Player, { type PlayerHandle } from "../components/Player";
import Timeline from "../components/Timeline";
import TranscriptCard from "../components/TranscriptCard";
import {
  fetchChannels,
  fetchRecordings,
  type Channel,
  type Recording,
  type Segment,
} from "../lib/api";
import { defaultRecordingsWindow, formatTaipei } from "../lib/time";

type WindowRange = { from: string; to: string };

export default function Home() {
  const [channels, setChannels] = useState<Channel[] | null>(null);
  const [recordings, setRecordings] = useState<Recording[]>([]);
  const [range, setRange] = useState<WindowRange | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [activeSegmentId, setActiveSegmentId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const playerRef = useRef<PlayerHandle>(null);

  useEffect(() => {
    let cancelled = false;
    async function load() {
      setLoading(true);
      setError(null);
      try {
        const w = defaultRecordingsWindow();
        const chans = await fetchChannels();
        if (cancelled) return;
        setChannels(chans);
        const channel = chans[0] ?? null;
        const rec = await fetchRecordings({
          from: w.from,
          to: w.to,
          channelIds: channel ? [channel.id] : undefined,
        });
        if (cancelled) return;
        setRange({ from: rec.from, to: rec.to });
        setRecordings(rec.items);
      } catch (e: unknown) {
        if (!cancelled) {
          setError(e instanceof Error ? e.message : "載入失敗");
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    }
    void load();
    return () => {
      cancelled = true;
    };
  }, []);

  const onSelect = useCallback((r: Recording) => {
    setSelectedId(r.id);
    setActiveSegmentId(null);
    playerRef.current?.stop();
  }, []);

  const onSegmentClick = useCallback(
    (segment: Segment) => {
      if (!selectedId) return;
      playerRef.current?.playSegment({
        recordingId: selectedId,
        startMs: segment.start_ms,
        endMs: segment.end_ms,
        segmentId: segment.id,
      });
    },
    [selectedId],
  );

  const channel = channels?.[0] ?? null;
  const selected = useMemo(
    () => recordings.find((r) => r.id === selectedId) ?? null,
    [recordings, selectedId],
  );
  const windowLabel = range
    ? `最近 6 小時（${formatTaipei(range.from)} ～ ${formatTaipei(range.to)}，台北時間）`
    : "最近 6 小時";

  return (
    <main className="page">
      <header className="header">
        <h1>無線電通聯時間軸</h1>
        <p className="meta" data-testid="window-label">
          視窗：{windowLabel}
        </p>
        {channel && (
          <p className="channel" data-testid="channel-label">
            頻道：{channel.name}
            {channel.frequency_mhz != null
              ? `（${channel.frequency_mhz} MHz）`
              : ""}
          </p>
        )}
        {channels && channels.length === 0 && (
          <p className="meta">目前沒有啟用中的頻道</p>
        )}
        {loading && <p className="meta">載入中…</p>}
        {error && <p className="error">載入失敗：{error}</p>}
      </header>
      <section className="timeline-slot" aria-label="時間軸">
        {range && channel ? (
          <Timeline
            from={range.from}
            to={range.to}
            channelLabel={channel.name}
            recordings={recordings}
            selectedId={selectedId}
            onSelect={onSelect}
          />
        ) : (
          !loading &&
          !error && <p className="placeholder">尚無頻道資料</p>
        )}
      </section>
      <section className="transcript-slot" aria-label="逐字稿">
        <TranscriptCard
          recording={selected}
          activeSegmentId={activeSegmentId}
          onSegmentClick={onSegmentClick}
        />
        {selected?.has_transcription && selected.audio_present && (
          <Player
            ref={playerRef}
            activeSegmentId={activeSegmentId}
            onActiveChange={setActiveSegmentId}
          />
        )}
      </section>
    </main>
  );
}
