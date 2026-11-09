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
import {
  formatSpan,
  MAX_SPAN_MS,
  MIN_SPAN_MS,
  spanLimitMessage,
  zoomStep,
} from "../lib/viewport";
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
  const [want, setWant] = useState<WindowRange | null>(null);
  const [isDefault, setIsDefault] = useState(true);
  const [date, setDate] = useState<string | null>(null);
  const [dateValue, setDateValue] = useState<string>(() => taipeiToday());
  const [channelIds, setChannelIds] = useState<string[] | null>(null);
  const [lastUpdated, setLastUpdated] = useState<Date | null>(null);
  const [pollFailed, setPollFailed] = useState(false);
  const [pollMs, setPollMs] = useState(DEFAULT_POLL_MS);
  useEffect(() => {
    setPollMs(resolvePollMs());
  }, []);

  const channelsRef = useRef(channels);
  channelsRef.current = channels;

  const refreshRecordings = useCallback(
    async (opts: { showLoading: boolean; isPoll: boolean }) => {
      if (opts.showLoading) {
        setLoading(true);
        setError(null);
      }
      try {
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

  const spanMs = range ? Date.parse(range.to) - Date.parse(range.from) : 6 * 3600000;
  const windowLabel = range
    ? `${isDefault ? "最近 6 小時" : date && want && want.from === taipeiDayWindow(date).from && want.to === taipeiDayWindow(date).to ? date : formatSpan(spanMs)}（${formatTaipei(range.from)} ～ ${formatTaipei(range.to)}，台北時間）`
    : "最近 6 小時";

  const doZoom = (dir: 1 | -1) => {
    if (!range) return;
    const v = zoomStep(
      { fromMs: Date.parse(range.from), toMs: Date.parse(range.to) },
      dir,
    );
    onRangeChange(v.fromMs, v.toMs);
  };

  return (
    <main className="page river-page">

      <section className="timeline-slot river-slot" aria-label="無線電河道">
        <header className="river-header">
          <h1>無線電河道</h1>
          <p className="meta" data-testid="window-label">
            視窗：{windowLabel}
          </p>
          {channels && channels.length === 0 && (
            <p className="meta">目前沒有啟用中的頻道</p>
          )}
          {loading && <p className="meta">載入中…</p>}
          {error && <p className="error">載入失敗：{error}</p>}
          {pollFailed && (
            <p className="error" data-testid="poll-error" role="status">
              更新失敗
            </p>
          )}
        </header>
        {/* 上方工具列：日期／最近 6 小時／頻道＋縮放（Bruce 2026-11-06 t35u／t36u） */}
        <div className="river-filter" data-testid="river-filter">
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
          <div className="zoom-bar" data-testid="zoom-bar">
            <button
              type="button"
              data-testid="zoom-in"
              aria-label="放大"
              disabled={spanMs <= MIN_SPAN_MS}
              onClick={() => doZoom(-1)}
            >
              ＋ 放大
            </button>
            <button
              type="button"
              data-testid="zoom-out"
              aria-label="縮小"
              disabled={spanMs >= MAX_SPAN_MS}
              onClick={() => doZoom(1)}
            >
              － 縮小
            </button>
            <span data-testid="zoom-span" data-span-ms={spanMs}>
              跨度：{formatSpan(spanMs)}
            </span>
            <span className="meta zoom-hint-inline">
              （拖曳平移；滾輪左右移；Shift＋拖曳選區間）
            </span>
          </div>
        </div>
        {range && channels && channels.length > 0 && visibleChannels?.length === 0 ? (
          <p className="placeholder" data-testid="no-channel">
            請至少選擇一個頻道
          </p>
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

      <section className="console" aria-label="控制台">
        <div className="console-right transcript-slot" aria-label="逐字稿">
          <TranscriptCard
            recording={selected}
            activeSegmentId={activeSegmentId}
            onSegmentsLoaded={onSegmentsLoaded}
          />
          {selected?.has_transcription && !selected.audio_present && (
            <>
              <p className="meta audio-expired" data-testid="audio-expired">
                音訊已過期
              </p>
              <p className="meta no-audio-note" data-testid="no-audio-note">
                此筆無錄音可播放（示範文字或音訊已過期），僅顯示逐字稿。
              </p>
            </>
          )}
          {selected?.has_transcription && selected.audio_present && (
            <Player
              recordingId={selected.id}
              segments={segments}
              activeSegmentId={activeSegmentId}
              onActiveChange={setActiveSegmentId}
            />
          )}
        </div>

        <div className="console-footer">
          {lastUpdated && (
            <p className="meta" data-testid="last-updated">
              上次更新：{formatTaipei(lastUpdated)}
            </p>
          )}
        </div>
      </section>
    </main>
  );
}
