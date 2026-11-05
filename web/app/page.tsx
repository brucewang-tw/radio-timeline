"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import FilterBar from "../components/FilterBar";
import Player from "../components/Player";
import Timeline from "../components/Timeline";
import TranscriptCard from "../components/TranscriptCard";
import {
  fetchChannels,
  fetchRecordings,
  type Channel,
  type Recording,
  type Segment,
} from "../lib/api";
import {
  defaultRecordingsWindow,
  formatTaipei,
  taipeiDayWindow,
  taipeiToday,
  toUtcIso,
} from "../lib/time";
import { formatSpan, spanLimitMessage } from "../lib/viewport";
import { DEFAULT_POLL_MS, resolvePollMs, usePolling } from "../lib/usePolling";

type WindowRange = { from: string; to: string };

export default function Home() {
  const [channels, setChannels] = useState<Channel[] | null>(null);
  const [recordings, setRecordings] = useState<Recording[]>([]);
  const [range, setRange] = useState<WindowRange | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [activeSegmentId, setActiveSegmentId] = useState<string | null>(null);
  const [segments, setSegments] = useState<Segment[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  // TK-28：查詢視窗（null = 預設最近 6 小時）
  const [want, setWant] = useState<WindowRange | null>(null);
  const [isDefault, setIsDefault] = useState(true);
  // TK-29：篩選（日期 null = 最近 6 小時；頻道 null = 全部）
  const [date, setDate] = useState<string | null>(null);
  const [dateValue, setDateValue] = useState<string>(() => taipeiToday());
  const [channelIds, setChannelIds] = useState<string[] | null>(null);
  // TK-30：輪詢狀態（失敗顯示「更新失敗」，不清除既有資料／選取）
  const [lastUpdated, setLastUpdated] = useState<Date | null>(null);
  const [pollFailed, setPollFailed] = useState(false);
  const [pollMs, setPollMs] = useState(DEFAULT_POLL_MS);
  useEffect(() => {
    setPollMs(resolvePollMs());
  }, []);

  // channels 只在首次載入取得；用 ref 讓 refresh 讀到最新值但不當依賴
  const channelsRef = useRef(channels);
  channelsRef.current = channels;

  const refreshRecordings = useCallback(
    async (opts: { showLoading: boolean; isPoll: boolean }) => {
      if (opts.showLoading) {
        setLoading(true);
        setError(null);
      }
      try {
        // 最近 6 小時：每次（含輪詢）重算「現在」；固定區間／日期則保留 want
        const w = want ?? defaultRecordingsWindow();
        const limit = spanLimitMessage({
          fromMs: Date.parse(w.from),
          toMs: Date.parse(w.to),
        });
        if (limit) {
          if (!opts.isPoll) setError(limit);
          return;
        }
        let chans = channelsRef.current;
        if (!chans) {
          chans = await fetchChannels();
          setChannels(chans);
          channelsRef.current = chans;
        }
        const ids = channelIds ?? chans.map((c) => c.id);
        if (chans.length && ids.length === 0) {
          setRange({ from: w.from, to: w.to });
          setRecordings([]);
          setLastUpdated(new Date());
          setPollFailed(false);
          return;
        }
        const rec = await fetchRecordings({
          from: w.from,
          to: w.to,
          channelIds: ids.length ? ids : undefined,
        });
        // 保留篩選／縮放／選取：不改 want、channelIds、selectedId
        setRange({ from: w.from, to: w.to });
        setRecordings(rec.items);
        setLastUpdated(new Date());
        setPollFailed(false);
        if (!opts.isPoll) setError(null);
      } catch (e: unknown) {
        if (opts.isPoll) {
          setPollFailed(true);
        } else {
          setError(e instanceof Error ? e.message : "載入失敗");
        }
      } finally {
        if (opts.showLoading) setLoading(false);
      }
    },
    [want, channelIds],
  );

  useEffect(() => {
    let cancelled = false;
    const t = setTimeout(() => {
      if (!cancelled) void refreshRecordings({ showLoading: true, isPoll: false });
    }, want ? 250 : 0);
    return () => {
      cancelled = true;
      clearTimeout(t);
    };
  }, [want, channelIds, refreshRecordings]);

  usePolling(
    () => refreshRecordings({ showLoading: false, isPoll: true }),
    pollMs,
    channels !== null,
  );

  const onRangeChange = useCallback((fromMs: number, toMs: number) => {
    const next = { from: toUtcIso(new Date(fromMs)), to: toUtcIso(new Date(toMs)) };
    setIsDefault(false);
    setWant(next);
    setRange(next);
  }, []);

  const onDateChange = useCallback((d: string) => {
    setDate(d);
    setDateValue(d);
    setIsDefault(false);
    const w = taipeiDayWindow(d);
    setWant(w);
    setRange(w);
  }, []);

  const onRecent = useCallback(() => {
    setDate(null);
    setIsDefault(true);
    setWant(null);
  }, []);

  const visibleChannels = useMemo(() => {
    if (!channels) return null;
    if (!channelIds) return channels;
    const s = new Set(channelIds);
    return channels.filter((c) => s.has(c.id));
  }, [channels, channelIds]);

  const onSelect = useCallback((r: Recording) => {
    setSelectedId(r.id);
    setActiveSegmentId(null);
    setSegments([]);
  }, []);

  const onSegmentsLoaded = useCallback((segs: Segment[]) => {
    setSegments(segs);
  }, []);

  const selected = useMemo(
    () => recordings.find((r) => r.id === selectedId) ?? null,
    [recordings, selectedId],
  );
  const windowLabel = range
    ? `${isDefault ? "最近 6 小時" : date && want && want.from === taipeiDayWindow(date).from && want.to === taipeiDayWindow(date).to ? date : formatSpan(Date.parse(range.to) - Date.parse(range.from))}（${formatTaipei(range.from)} ～ ${formatTaipei(range.to)}，台北時間）`
    : "最近 6 小時";

  return (
    <main className="page">
      <header className="header">
        <h1>無線電通聯時間軸</h1>
        <p className="meta" data-testid="window-label">
          視窗：{windowLabel}
        </p>
        {channels && channels.length > 0 && (
          <p className="channel" data-testid="channel-label">
            頻道：{channels.length} 個
          </p>
        )}
        {channels && channels.length === 0 && (
          <p className="meta">目前沒有啟用中的頻道</p>
        )}
        {channels && channels.length > 0 && (
          <FilterBar
            channels={channels}
            selectedChannelIds={channelIds ?? channels.map((c) => c.id)}
            date={date}
            dateValue={dateValue}
            onDateChange={onDateChange}
            onRecent={onRecent}
            onChannelsChange={setChannelIds}
          />
        )}
        {lastUpdated && (
          <p className="meta" data-testid="last-updated">
            上次更新：{formatTaipei(lastUpdated)}
          </p>
        )}
        {pollFailed && (
          <p className="error" data-testid="poll-error" role="status">
            更新失敗
          </p>
        )}
        {loading && <p className="meta">載入中…</p>}
        {error && <p className="error">載入失敗：{error}</p>}
      </header>
      <section className="timeline-slot" aria-label="時間軸">
        {range && channels && channels.length > 0 && visibleChannels?.length === 0 ? (
          <p className="placeholder" data-testid="no-channel">請至少選擇一個頻道</p>
        ) : range && visibleChannels && visibleChannels.length > 0 ? (
          <Timeline
            from={range.from}
            to={range.to}
            channels={visibleChannels}
            recordings={recordings}
            selectedId={selectedId}
            onSelect={onSelect}
            onRangeChange={onRangeChange}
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
          onSegmentsLoaded={onSegmentsLoaded}
        />
        {selected?.has_transcription && selected.audio_present && (
          <Player
            recordingId={selected.id}
            segments={segments}
            activeSegmentId={activeSegmentId}
            onActiveChange={setActiveSegmentId}
          />
        )}
      </section>
    </main>
  );
}
