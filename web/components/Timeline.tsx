"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import type { Channel, Recording } from "../lib/api";
import { groupBlocks } from "../lib/grouping";
import { formatTaipeiClock, parseUtc } from "../lib/time";
import {
  MAX_SPAN_MS,
  MIN_SPAN_MS,
  formatSpan,
  selectRange,
  spanLimitMessage,
  zoomStep,
} from "../lib/viewport";

export type TimelineProps = {
  /** 視窗起點（UTC ISO） */
  from: string;
  /** 視窗終點（UTC ISO） */
  to: string;
  /** 啟用中的頻道（API 已只回 is_active）；依 sort_order 排成固定泳道 */
  channels: Channel[];
  recordings: Recording[];
  selectedId: string | null;
  onSelect: (recording: Recording) => void;
  /** TK-28：縮放／拖曳選取後回報新視窗（UTC epoch ms） */
  onRangeChange?: (fromMs: number, toMs: number) => void;
};

const WIDTH = 960;
const LABEL_W = 120;
const PAD_Y = 18;
const LANE_H = 44;
const LANE_GAP = 6;
const AXIS_H = 34;

function clamp(n: number, lo: number, hi: number): number {
  return Math.max(lo, Math.min(hi, n));
}

/**
 * 多頻道固定泳道水平時間軸（SVG，F-002／T-003）。
 * 每個啟用頻道一條泳道，依 sort_order（同值以 channel_key）由上而下排列。
 * 區塊寬度 = 時長；has_transcription →「已轉錄」，否則「轉錄中」（T-008）。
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
  const plotW = WIDTH - LABEL_W - 16;

  const lanes = useMemo(
    () =>
      [...channels].sort(
        (a, b) =>
          a.sort_order - b.sort_order ||
          a.channel_key.localeCompare(b.channel_key),
      ),
    [channels],
  );
  const laneIndex = useMemo(
    () => new Map(lanes.map((c, i) => [c.id, i])),
    [lanes],
  );
  const laneY = (i: number) => PAD_Y + i * (LANE_H + LANE_GAP);
  const lanesBottom = laneY(lanes.length) - LANE_GAP;
  const HEIGHT = lanesBottom + AXIS_H;
  const AXIS_Y = HEIGHT - 12;

  const ticks = useMemo(() => {
    const count = 7;
    return Array.from({ length: count }, (_, i) => {
      const t = fromMs + (span * i) / (count - 1);
      return { t, x: LABEL_W + (plotW * i) / (count - 1) };
    });
  }, [fromMs, span, plotW]);

  const blocks = useMemo(() => {
    return recordings.flatMap((r) => {
      const lane = laneIndex.get(r.channel_id);
      if (lane === undefined) return [];
      const start = parseUtc(r.started_at).getTime();
      const end = parseUtc(r.ended_at).getTime();
      const x0 = LABEL_W + ((start - fromMs) / span) * plotW;
      const x1 = LABEL_W + ((end - fromMs) / span) * plotW;
      const left = clamp(x0, LABEL_W, LABEL_W + plotW);
      const right = clamp(Math.max(x1, x0 + 2), LABEL_W, LABEL_W + plotW);
      const width = Math.max(right - left, 3);
      return [{ r, lane, left, width, y: PAD_Y + lane * (LANE_H + LANE_GAP) }];
    });
  }, [recordings, laneIndex, fromMs, span, plotW]);

  // TK-27：同泳道相鄰間隔 < GROUP_GAP_PX 合併為群組；單筆仍照原樣畫
  const { singles, groups } = useMemo(() => {
    const byLane = new Map<number, typeof blocks>();
    for (const b of blocks) {
      const arr = byLane.get(b.lane) ?? [];
      arr.push(b);
      byLane.set(b.lane, arr);
    }
    const singles: typeof blocks = [];
    const groups: { key: string; y: number; left: number; width: number; members: typeof blocks }[] = [];
    for (const [, arr] of byLane) {
      for (const g of groupBlocks(arr.map((b) => ({ item: b, left: b.left, width: b.width })))) {
        if (g.items.length === 1) singles.push(g.items[0].item);
        else {
          const members = g.items.map((x) => x.item);
          groups.push({ key: members[0].r.id, y: members[0].y, left: g.left, width: g.right - g.left, members });
        }
      }
    }
    return { singles, groups };
  }, [blocks]);
  // TK-28：縮放（滾輪／按鈕）與拖曳選取區間
  const svgRef = useRef<SVGSVGElement>(null);
  const view = { fromMs, toMs };
  const toSvgX = (clientX: number) => {
    const rect = svgRef.current?.getBoundingClientRect();
    if (!rect || rect.width === 0) return LABEL_W;
    return ((clientX - rect.left) * WIDTH) / rect.width;
  };
  const xToMs = (x: number) => fromMs + ((clamp(x, LABEL_W, LABEL_W + plotW) - LABEL_W) / plotW) * span;
  const [drag, setDrag] = useState<{ x0: number; x1: number } | null>(null);
  const [hint, setHint] = useState<string | null>(null);
  const emit = (v: { fromMs: number; toMs: number }) => {
    const msg = spanLimitMessage(v);
    if (msg) {
      setHint(msg);
      return;
    }
    if (v.toMs - v.fromMs >= MAX_SPAN_MS && span >= MAX_SPAN_MS) setHint("已是最大範圍（24 小時）");
    else if (v.toMs - v.fromMs <= MIN_SPAN_MS && span <= MIN_SPAN_MS) setHint("已是最小範圍（15 分鐘）");
    else setHint(null);
    if (v.fromMs !== fromMs || v.toMs !== toMs) onRangeChange?.(v.fromMs, v.toMs);
  };
  const emitRef = useRef(emit);
  emitRef.current = emit;
  const viewRef = useRef(view);
  viewRef.current = view;
  const xToMsRef = useRef(xToMs);
  xToMsRef.current = xToMs;
  useEffect(() => {
    const el = svgRef.current;
    if (!el) return;
    const onWheel = (e: WheelEvent) => {
      if (e.deltaY === 0) return;
      e.preventDefault();
      const rect = el.getBoundingClientRect();
      const x = ((e.clientX - rect.left) * WIDTH) / rect.width;
      emitRef.current(zoomStep(viewRef.current, e.deltaY < 0 ? -1 : 1, xToMsRef.current(x)));
    };
    el.addEventListener("wheel", onWheel, { passive: false });
    return () => el.removeEventListener("wheel", onWheel);
  }, []);
  const onPlotDown = (e: React.PointerEvent<SVGRectElement>) => {
    if (e.button !== 0) return;
    const x = toSvgX(e.clientX);
    (e.target as Element).setPointerCapture?.(e.pointerId);
    setDrag({ x0: x, x1: x });
  };
  const onPlotMove = (e: React.PointerEvent<SVGRectElement>) => {
    if (drag) setDrag({ ...drag, x1: toSvgX(e.clientX) });
  };
  const onPlotUp = (e: React.PointerEvent<SVGRectElement>) => {
    if (!drag) return;
    const x1 = toSvgX(e.clientX);
    setDrag(null);
    if (Math.abs(x1 - drag.x0) < 4) return; // 視為點擊，不改區間
    emit(selectRange(xToMs(drag.x0), xToMs(x1)));
  };

  const [openGroup, setOpenGroup] = useState<string | null>(null);
  const opened = groups.find((g) => g.key === openGroup) ?? null;

  return (
    <div className="timeline" data-testid="timeline">
      <div className="zoom-bar">
        <button type="button" data-testid="zoom-in" aria-label="放大" disabled={span <= MIN_SPAN_MS}
          onClick={() => emit(zoomStep(view, -1))}>＋ 放大</button>
        <button type="button" data-testid="zoom-out" aria-label="縮小" disabled={span >= MAX_SPAN_MS}
          onClick={() => emit(zoomStep(view, 1))}>－ 縮小</button>
        <span data-testid="zoom-span" data-span-ms={span}>跨度：{formatSpan(span)}</span>
        <span className="meta">（滾輪縮放；在泳道上拖曳可選取區間）</span>
        {hint && <span className="zoom-hint" role="status" data-testid="range-hint">{hint}</span>}
      </div>
      <svg
        ref={svgRef}
        viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
        width="100%"
        role="img"
        aria-label={`${lanes.length} 個頻道時間軸，跨度 ${formatSpan(span)}`}
      >
        <rect x={0} y={0} width={WIDTH} height={HEIGHT} fill="#fff" />
        {lanes.map((c, i) => (
          <g key={c.id} data-testid="lane" data-channel-key={c.channel_key}>
            <text
              x={8}
              y={laneY(i) + LANE_H / 2 + 4}
              className="lane-label"
              data-testid="lane-label"
            >
              <title>
                {c.name}
                {c.frequency_mhz != null ? `（${c.frequency_mhz} MHz）` : ""}
              </title>
              {c.name}
            </text>
            <rect
              x={LABEL_W}
              y={laneY(i)}
              width={plotW}
              height={LANE_H}
              className="lane-bg"
              data-testid="lane-plot"
              style={{ cursor: "crosshair", touchAction: "none" }}
              onPointerDown={onPlotDown}
              onPointerMove={onPlotMove}
              onPointerUp={onPlotUp}
            />
          </g>
        ))}
        {ticks.map((tick) => (
          <g key={tick.t}>
            <line
              x1={tick.x}
              y1={PAD_Y}
              x2={tick.x}
              y2={lanesBottom}
              className="grid"
            />
            <text x={tick.x} y={AXIS_Y} textAnchor="middle" className="tick">
              {formatTaipeiClock(new Date(tick.t))}
            </text>
          </g>
        ))}
        {drag && Math.abs(drag.x1 - drag.x0) >= 1 && (
          <rect
            x={clamp(Math.min(drag.x0, drag.x1), LABEL_W, LABEL_W + plotW)}
            y={PAD_Y}
            width={Math.abs(clamp(drag.x1, LABEL_W, LABEL_W + plotW) - clamp(drag.x0, LABEL_W, LABEL_W + plotW))}
            height={lanesBottom - PAD_Y}
            className="drag-sel"
            data-testid="drag-selection"
            style={{ pointerEvents: "none" }}
          />
        )}
        {singles.map(({ r, left, width, y }) => {
          const done = r.has_transcription;
          const selected = r.id === selectedId;
          const expired = !r.audio_present;
          const statusLabel = (done ? "已轉錄" : "轉錄中") + (expired ? "（音訊已過期）" : "");
          return (
            <g key={r.id}>
              <title>
                {statusLabel}
                {r.preview ? `：${r.preview}` : ""}
              </title>
              <rect
                x={left}
                y={y + 6}
                width={width}
                height={LANE_H - 12}
                rx={3}
                className={`block ${done ? "done" : "pending"}${expired ? " expired" : ""}${selected ? " selected" : ""}`}
                role="button"
                tabIndex={0}
                data-testid={`recording-${r.id}`}
                data-status={done ? "done" : "pending"}
                data-expired={expired ? "true" : undefined}
                aria-label={`${statusLabel}，時長 ${Math.round(r.duration_ms / 1000)} 秒`}
                aria-pressed={selected}
                onClick={() => onSelect(r)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    onSelect(r);
                  }
                }}
              />
              {width >= 36 && (
                <text
                  x={left + 4}
                  y={y + LANE_H / 2 + 4}
                  className="block-label"
                  style={{ pointerEvents: "none" }}
                >
                  {done ? "已轉錄" : "轉錄中"}
                </text>
              )}
            </g>
          );
        })}
        {groups.map((g) => {
          const open = g.key === openGroup;
          const label = `群組 ${g.members.length} 筆`;
          const toggle = () => setOpenGroup(open ? null : g.key);
          return (
            <g key={`g-${g.key}`}>
              <title>{label}（點擊列出清單）</title>
              <rect
                x={g.left}
                y={g.y + 4}
                width={Math.max(g.width, 14)}
                height={LANE_H - 8}
                rx={4}
                className={`block group${open ? " selected" : ""}`}
                role="button"
                tabIndex={0}
                data-testid={`group-${g.key}`}
                data-count={g.members.length}
                aria-label={label}
                aria-expanded={open}
                onClick={toggle}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    toggle();
                  }
                }}
              />
              <text
                x={g.left + Math.max(g.width, 14) / 2}
                y={g.y + LANE_H / 2 + 4}
                textAnchor="middle"
                className="group-count"
                style={{ pointerEvents: "none" }}
              >
                {g.members.length}
              </text>
            </g>
          );
        })}
      </svg>
      {opened && (
        <div className="group-list" data-testid="group-list">
          <div className="group-list-head">
            <strong>群組 {opened.members.length} 筆</strong>
            <button type="button" onClick={() => setOpenGroup(null)}>
              關閉
            </button>
          </div>
          <ul>
            {[...opened.members]
              .sort((a, b) => a.r.started_at.localeCompare(b.r.started_at))
              .map(({ r }) => (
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
                    {r.has_transcription ? "已轉錄" : "轉錄中"}
                    {!r.audio_present ? "｜音訊已過期" : ""}
                    {r.preview ? `｜${r.preview}` : ""}
                  </button>
                </li>
              ))}
          </ul>
        </div>
      )}
      <ul className="legend" aria-hidden="true">
        <li>
          <span className="swatch done" />
          已轉錄
        </li>
        <li>
          <span className="swatch pending" />
          轉錄中
        </li>
        <li>
          <span className="swatch group" />
          群組（數字為筆數）
        </li>
        <li>
          <span className="swatch expired" />
          音訊已過期
        </li>
      </ul>
      <p className="selection" data-testid="selection">
        {selectedId
          ? `已選取錄音 ${selectedId}`
          : "點選區塊以選取錄音（逐字稿於後續 Task）"}
      </p>
    </div>
  );
}
