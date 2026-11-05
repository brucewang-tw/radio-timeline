"use client";

import { useMemo } from "react";
import type { Channel, Recording } from "../lib/api";
import { formatTaipeiClock, parseUtc } from "../lib/time";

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
      return [{ r, left, width, y: PAD_Y + lane * (LANE_H + LANE_GAP) }];
    });
  }, [recordings, laneIndex, fromMs, span, plotW]);

  return (
    <div className="timeline" data-testid="timeline">
      <svg
        viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
        width="100%"
        role="img"
        aria-label={`${lanes.length} 個頻道時間軸，最近 6 小時`}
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
        {blocks.map(({ r, left, width, y }) => {
          const done = r.has_transcription;
          const selected = r.id === selectedId;
          const statusLabel = done ? "已轉錄" : "轉錄中";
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
                className={`block ${done ? "done" : "pending"}${selected ? " selected" : ""}`}
                role="button"
                tabIndex={0}
                data-testid={`recording-${r.id}`}
                data-status={done ? "done" : "pending"}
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
                  {statusLabel}
                </text>
              )}
            </g>
          );
        })}
      </svg>
      <ul className="legend" aria-hidden="true">
        <li>
          <span className="swatch done" />
          已轉錄
        </li>
        <li>
          <span className="swatch pending" />
          轉錄中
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
