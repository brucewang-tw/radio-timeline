"use client";

import { useEffect, useMemo, useRef, useState, type CSSProperties } from "react";
import type { Channel, Recording } from "../lib/api";
import { BUBBLE_W, layoutBubbles } from "../lib/grouping";
import { formatTaipeiClock, parseUtc } from "../lib/time";
import {
  MAX_SPAN_MS,
  MIN_SPAN_MS,
  selectRange,
  spanLimitMessage,
} from "../lib/viewport";

export type TimelineProps = {
  from: string;
  to: string;
  channels: Channel[];
  recordings: Recording[];
  selectedId: string | null;
  onSelect: (recording: Recording) => void;
  onRangeChange?: (fromMs: number, toMs: number) => void;
};

const LABEL_W = 118;
/**
 * Bruce 2026-11-09：泳道再縮 1/4（134→100）以減少誤觸。
 * 3 條錯位軌道保留。lane = LANE_PAD_Y×2 + TRACK_COUNT×TRACK_H。
 */
const TRACK_H = 32;
const TRACK_COUNT = 3;
const LANE_PAD_Y = 2;
/** 氣泡卡片高度（單行：色塊＋預覽文字），需小於 TRACK_H。 */
const BUBBLE_H = 26;
const AXIS_H = 30;
const PLOT_MIN_W = 900;

const CHANNEL_PALETTE = [
  "#E11D48",
  "#2563EB",
  "#16A34A",
  "#EA580C",
  "#7C3AED",
  "#0891B2",
];

function clamp(n: number, lo: number, hi: number): number {
  return Math.max(lo, Math.min(hi, n));
}

function channelColor(channels: Channel[], channelId: string): string {
  const idx = channels.findIndex((c) => c.id === channelId);
  return CHANNEL_PALETTE[(idx >= 0 ? idx : 0) % CHANNEL_PALETTE.length];
}

function previewText(r: Recording): string {
  if (r.preview && r.preview.trim()) return r.preview.trim();
  return r.has_transcription ? "（無預覽）" : "轉錄中…";
}

/**
 * 無線電河道時間軸（F-002／Bruce 2026-11-06）。
 * 固定泳道＋毛玻璃氣泡（寬度依內容，非時長）；錯位軌道後仍重疊才群組。
 * 空白拖曳／滾輪＝平移；Shift＋拖曳＝區間選取；縮放由外層按鈕負責。
 */
export default function Timeline({
  from,
  to,
  channels,
  recordings,
  selectedId,
  onSelect,
  onRangeChange,
}: TimelineProps) {
  const fromMs = parseUtc(from).getTime();
  const toMs = parseUtc(to).getTime();
  const span = Math.max(toMs - fromMs, 1);

  const lanes = useMemo(
    () =>
      [...channels].sort(
        (a, b) =>
          a.sort_order - b.sort_order ||
          a.channel_key.localeCompare(b.channel_key),
      ),
    [channels],
  );

  const laneH = LANE_PAD_Y * 2 + TRACK_COUNT * TRACK_H;
  const riverH = lanes.length * laneH + AXIS_H;

  const plotRef = useRef<HTMLDivElement>(null);
  const [plotW, setPlotW] = useState(PLOT_MIN_W);
  useEffect(() => {
    const el = plotRef.current;
    if (!el) return;
    const measure = () => {
      const w = el.clientWidth;
      if (w > 0) setPlotW(Math.max(w, PLOT_MIN_W));
    };
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => ro.disconnect();
  }, [lanes.length]);

  const ticks = useMemo(() => {
    const count = 7;
    return Array.from({ length: count }, (_, i) => {
      const t = fromMs + (span * i) / (count - 1);
      return { t, x: (plotW * i) / (count - 1) };
    });
  }, [fromMs, span, plotW]);

  const byChannel = useMemo(() => {
    const m = new Map<string, Recording[]>();
    for (const c of lanes) m.set(c.id, []);
    for (const r of recordings) {
      const arr = m.get(r.channel_id);
      if (arr) arr.push(r);
    }
    return m;
  }, [recordings, lanes]);

  const laneLayouts = useMemo(() => {
    return lanes.map((c) => {
      const recs = byChannel.get(c.id) ?? [];
      const nodes = layoutBubbles(recs, (r) => {
        const start = parseUtc(r.started_at).getTime();
        return ((start - fromMs) / span) * plotW;
      });
      return { channel: c, nodes };
    });
  }, [lanes, byChannel, fromMs, span, plotW]);

  const [dragSel, setDragSel] = useState<{ x0: number; x1: number } | null>(
    null,
  );
  const [panOffsetPx, setPanOffsetPx] = useState(0);
  const [hint, setHint] = useState<string | null>(null);
  const [openGroup, setOpenGroup] = useState<string | null>(null);
  const panRef = useRef<{
    pointerId: number;
    startX: number;
    fromMs: number;
    toMs: number;
  } | null>(null);
  const shiftRef = useRef<{ pointerId: number; x0: number } | null>(null);
  const wheelAcc = useRef(0);
  const wheelTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const viewRef = useRef({ fromMs, toMs, span, plotW });
  viewRef.current = { fromMs, toMs, span, plotW };

  const emit = (v: { fromMs: number; toMs: number }) => {
    const msg = spanLimitMessage(v);
    if (msg) {
      setHint(msg);
      return;
    }
    const nextSpan = v.toMs - v.fromMs;
    const cur = viewRef.current;
    if (nextSpan >= MAX_SPAN_MS && cur.span >= MAX_SPAN_MS)
      setHint("已是最大範圍（24 小時）");
    else if (nextSpan <= MIN_SPAN_MS && cur.span <= MIN_SPAN_MS)
      setHint("已是最小範圍（15 分鐘）");
    else setHint(null);
    if (v.fromMs !== cur.fromMs || v.toMs !== cur.toMs)
      onRangeChange?.(v.fromMs, v.toMs);
  };

  const clientToPlotX = (clientX: number) => {
    const rect = plotRef.current?.getBoundingClientRect();
    if (!rect || rect.width === 0) return 0;
    return ((clientX - rect.left) / rect.width) * plotW;
  };
  const xToMs = (x: number) =>
    fromMs + (clamp(x, 0, plotW) / plotW) * span;

  // 滾輪：左右平移（debounce 合併）
  useEffect(() => {
    const el = plotRef.current;
    if (!el) return;
    const onWheel = (e: WheelEvent) => {
      if (e.deltaY === 0 && e.deltaX === 0) return;
      e.preventDefault();
      const dx = e.deltaX !== 0 ? e.deltaX : e.deltaY;
      wheelAcc.current += dx;
      if (wheelTimer.current) clearTimeout(wheelTimer.current);
      wheelTimer.current = setTimeout(() => {
        const { fromMs: f, toMs: t, span: s, plotW: w } = viewRef.current;
        const shiftMs = (wheelAcc.current / w) * s;
        wheelAcc.current = 0;
        emit({ fromMs: f + shiftMs, toMs: t + shiftMs });
      }, 40);
    };
    el.addEventListener("wheel", onWheel, { passive: false });
    return () => {
      el.removeEventListener("wheel", onWheel);
      if (wheelTimer.current) clearTimeout(wheelTimer.current);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const onPlotPointerDown = (e: React.PointerEvent<HTMLDivElement>) => {
    if (e.button !== 0) return;
    const target = e.target as HTMLElement;
    if (target.closest("[data-bubble], .group-list")) return;
    const x = clientToPlotX(e.clientX);
    e.currentTarget.setPointerCapture?.(e.pointerId);
    if (e.shiftKey) {
      shiftRef.current = { pointerId: e.pointerId, x0: x };
      setDragSel({ x0: x, x1: x });
      panRef.current = null;
      setPanOffsetPx(0);
    } else {
      panRef.current = {
        pointerId: e.pointerId,
        startX: e.clientX,
        fromMs,
        toMs,
      };
      shiftRef.current = null;
      setDragSel(null);
    }
  };

  const onPlotPointerMove = (e: React.PointerEvent<HTMLDivElement>) => {
    if (shiftRef.current && shiftRef.current.pointerId === e.pointerId) {
      setDragSel({ x0: shiftRef.current.x0, x1: clientToPlotX(e.clientX) });
      return;
    }
    const pan = panRef.current;
    if (!pan || pan.pointerId !== e.pointerId) return;
    setPanOffsetPx(e.clientX - pan.startX);
  };

  const onPlotPointerUp = (e: React.PointerEvent<HTMLDivElement>) => {
    if (shiftRef.current && shiftRef.current.pointerId === e.pointerId) {
      const x1 = clientToPlotX(e.clientX);
      const x0 = shiftRef.current.x0;
      shiftRef.current = null;
      setDragSel(null);
      if (Math.abs(x1 - x0) >= 4) emit(selectRange(xToMs(x0), xToMs(x1)));
      return;
    }
    const pan = panRef.current;
    if (pan && pan.pointerId === e.pointerId) {
      const dxPx = e.clientX - pan.startX;
      panRef.current = null;
      setPanOffsetPx(0);
      if (Math.abs(dxPx) >= 4) {
        const s = pan.toMs - pan.fromMs;
        const shiftMs = -(dxPx / plotW) * s;
        emit({ fromMs: pan.fromMs + shiftMs, toMs: pan.toMs + shiftMs });
      }
    }
  };

  const opened = useMemo(() => {
    if (!openGroup) return null;
    for (const layout of laneLayouts) {
      for (const n of layout.nodes) {
        if (n.kind === "group" && n.items[0]?.id === openGroup) {
          return { key: openGroup, members: n.items, channel: layout.channel };
        }
      }
    }
    return null;
  }, [openGroup, laneLayouts]);

  return (
    <div className="timeline river-timeline" data-testid="timeline">
      <div className="river-shell" data-testid="river-shell" style={{ height: riverH }}>
        <div className="river-lanes-labels" style={{ width: LABEL_W }}>
          {lanes.map((c) => (
            <div
              key={c.id}
              className="lane-label-row"
              style={{ height: laneH }}
              data-testid="lane"
              data-channel-key={c.channel_key}
            >
              <span
                className="lane-label"
                data-testid="lane-label"
                title={
                  c.name +
                  (c.frequency_mhz != null ? `（${c.frequency_mhz} MHz）` : "")
                }
              >
                <i
                  className="lane-swatch"
                  style={{ background: channelColor(lanes, c.id) }}
                />
                {c.name}
              </span>
            </div>
          ))}
        </div>

        <div
          className="river-plot"
          ref={plotRef}
          data-testid="river-plot"
          style={{
            height: riverH,
            cursor: dragSel ? "col-resize" : panOffsetPx ? "grabbing" : "grab",
          }}
          onPointerDown={onPlotPointerDown}
          onPointerMove={onPlotPointerMove}
          onPointerUp={onPlotPointerUp}
          onPointerCancel={onPlotPointerUp}
        >
          <div
            className="river-plot-inner"
            style={{
              transform:
                panOffsetPx !== 0 ? `translateX(${panOffsetPx}px)` : undefined,
            }}
          >
            {lanes.map((c, laneIdx) => {
              const layout = laneLayouts[laneIdx];
              const top = laneIdx * laneH;
              return (
                <div
                  key={c.id}
                  className="lane-plot"
                  data-testid="lane-plot"
                  data-channel-key={c.channel_key}
                  style={{ top, height: laneH }}
                >
                  {layout.nodes.map((n) => {
                    if (n.kind === "single") {
                      const r = n.item;
                      const done = r.has_transcription;
                      const selected = r.id === selectedId;
                      const expired = !r.audio_present;
                      const statusLabel =
                        (done ? "已轉錄" : "轉錄中") +
                        (expired ? "（音訊已過期）" : "");
                      const trackTop =
                        LANE_PAD_Y + n.track * TRACK_H + (TRACK_H - BUBBLE_H) / 2;
                      const stemH =
                        laneH - trackTop - BUBBLE_H + (lanes.length - 1 - laneIdx) * laneH;
                      return (
                        <div
                          key={r.id}
                          className="bubble-wrap"
                          style={{
                            left: n.left,
                            top: trackTop,
                            width: n.width,
                            height: BUBBLE_H,
                          }}
                        >
                          <div
                            className="bubble-stem"
                            style={{ height: Math.max(stemH, 12) }}
                            aria-hidden
                          />
                          <button
                            type="button"
                            data-bubble
                            data-testid={`recording-${r.id}`}
                            data-status={done ? "done" : "pending"}
                            data-expired={expired ? "true" : undefined}
                            aria-label={`${statusLabel}，時長 ${Math.round(r.duration_ms / 1000)} 秒`}
                            aria-pressed={selected}
                            className={`bubble${done ? " done" : " pending"}${expired ? " expired" : ""}${selected ? " selected" : ""}`}
                            style={
                              {
                                "--pill": channelColor(lanes, r.channel_id),
                              } as CSSProperties
                            }
                            onClick={(ev) => {
                              ev.stopPropagation();
                              onSelect(r);
                            }}
                          >
                            {/* t36u：不顯示「已轉錄」；保留頻道色塊，轉錄中才標字 */}
                            {done ? (
                              <span className="bubble-pill swatch" aria-hidden />
                            ) : (
                              <span className="bubble-pill">轉錄中</span>
                            )}
                            <span className="bubble-text">{previewText(r)}</span>
                          </button>
                        </div>
                      );
                    }
                    const key = n.items[0].id;
                    const open = key === openGroup;
                    const trackTop =
                      LANE_PAD_Y + n.track * TRACK_H + (TRACK_H - BUBBLE_H) / 2;
                    const label = `群組 ${n.items.length} 筆`;
                    const toggle = () => setOpenGroup(open ? null : key);
                    return (
                      <div
                        key={`g-${key}`}
                        className="bubble-wrap"
                        style={{
                          left: n.left,
                          top: trackTop,
                          width: n.width,
                          height: BUBBLE_H,
                        }}
                      >
                        <div
                          className="bubble-stem"
                          style={{
                            height: Math.max(
                              laneH - trackTop - BUBBLE_H + (lanes.length - 1 - laneIdx) * laneH,
                              12,
                            ),
                          }}
                          aria-hidden
                        />
                        <button
                          type="button"
                          data-bubble
                          data-testid={`group-${key}`}
                          data-count={n.items.length}
                          aria-label={label}
                          aria-expanded={open}
                          className={`bubble group${open ? " selected" : ""}`}
                          style={
                            {
                              "--pill": channelColor(lanes, c.id),
                            } as CSSProperties
                          }
                          onClick={(ev) => {
                            ev.stopPropagation();
                            toggle();
                          }}
                        >
                          <span className="bubble-pill">群組</span>
                          <span className="bubble-text">
                            {n.items.length} 筆通聯靠近，點擊查看清單
                          </span>
                          <span className="group-count" aria-hidden>
                            {n.items.length}
                          </span>
                        </button>
                      </div>
                    );
                  })}
                </div>
              );
            })}

            <div className="time-ruler" style={{ height: AXIS_H }}>
              {ticks.map((tick) => (
                <div
                  key={tick.t}
                  className="tick-wrap"
                  style={{ left: tick.x }}
                >
                  <span className="tick-line" />
                  <span className="tick">
                    {formatTaipeiClock(new Date(tick.t))}
                  </span>
                </div>
              ))}
            </div>
          </div>

          {dragSel && Math.abs(dragSel.x1 - dragSel.x0) >= 1 && (
            <div
              className="drag-sel"
              data-testid="drag-selection"
              style={{
                left: Math.min(dragSel.x0, dragSel.x1),
                width: Math.abs(dragSel.x1 - dragSel.x0),
              }}
            />
          )}
        </div>
      </div>

      {opened && (
        <div className="group-list" data-testid="group-list">
          <div className="group-list-head">
            <strong>
              群組 {opened.members.length} 筆（{opened.channel.name}）
            </strong>
            <button type="button" onClick={() => setOpenGroup(null)}>
              關閉
            </button>
          </div>
          <ul>
            {[...opened.members]
              .sort((a, b) => a.started_at.localeCompare(b.started_at))
              .map((r) => (
                <li key={r.id}>
                  <button
                    type="button"
                    data-testid={`group-item-${r.id}`}
                    aria-pressed={r.id === selectedId}
                    className={r.id === selectedId ? "selected" : undefined}
                    onClick={() => onSelect(r)}
                  >
                    {formatTaipeiClock(parseUtc(r.started_at))}｜
                    {Math.round(r.duration_ms / 1000)} 秒｜
                    {r.has_transcription ? "" : "轉錄中"}
                    {!r.audio_present ? (r.has_transcription ? "音訊已過期" : "｜音訊已過期") : ""}
                    {r.preview ? `｜${r.preview}` : ""}
                  </button>
                </li>
              ))}
          </ul>
        </div>
      )}

      {hint && (
        <span className="zoom-hint" role="status" data-testid="range-hint">
          {hint}
        </span>
      )}

      {/* t36u：不在畫面上顯示錄音 uuid；僅供螢幕閱讀器 */}
      <p className="sr-only" data-testid="selection" aria-live="polite">
        {selectedId ? "已選取通聯" : "點選氣泡以選取通聯"}
      </p>
      <span className="sr-only" data-bubble-width={BUBBLE_W}>
        bubble-width
      </span>
    </div>
  );
}
