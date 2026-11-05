"use client";

import { useMemo } from "react";
import type { Recording } from "../lib/api";
import { formatTaipeiClock, parseUtc } from "../lib/time";

export type TimelineProps = {
  /** 視窗起點（UTC ISO） */
  from: string;
  /** 視窗終點（UTC ISO） */
  to: string;
  /** 泳道標籤（單頻道名稱） */
  channelLabel: string;
  recordings: Recording[];
  selectedId: string | null;
  onSelect: (recording: Recording) => void;
};

const WIDTH = 960;
const HEIGHT = 96;
const LABEL_W = 120;
const PAD_Y = 18;
const LANE_H = 44;
const AXIS_Y = HEIGHT - 18;

function clamp(n: number, lo: number, hi: number): number {
  return Math.max(lo, Math.min(hi, n));
}

/**
 * 單頻道水平時間軸（SVG）。
 * 區塊寬度 = 時長；has_transcription →「已轉錄」，否則「轉錄中」（T-008）。
 */
export default function Timeline({
  from,
  to,
  channelLabel,
  recordings,
  selectedId,
  onSelect,
}: TimelineProps) {
  const fromMs = parseUtc(from).getTime();
  const toMs = parseUtc(to).getTime();
  const span = Math.max(toMs - fromMs, 1);
  const plotW = WIDTH - LABEL_W - 16;

  const ticks = useMemo(() => {
    const count = 7;
    return Array.from({ length: count }, (_, i) => {
      const t = fromMs + (span * i) / (count - 1);
      return { t, x: LABEL_W + (plotW * i) / (count - 1) };
    });
  }, [fromMs, span, plotW]);

  const blocks = useMemo(() => {
    return recordings.map((r) => {
      const start = parseUtc(r.started_at).getTime();
      const end = parseUtc(r.ended_at).getTime();
      const x0 = LABEL_W + ((start - fromMs) / span) * plotW;
      const x1 = LABEL_W + ((end - fromMs) / span) * plotW;
      const left = clamp(x0, LABEL_W, LABEL_W + plotW);
      const right = clamp(Math.max(x1, x0 + 2), LABEL_W, LABEL_W + plotW);
      const width = Math.max(right - left, 3);
      return { r, left, width };
    });
  }, [recordings, fromMs, span, plotW]);

  return (
    <div className="timeline" data-testid="timeline">
      <svg
        viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
        width="100%"
        role="img"
        aria-label={`${channelLabel} 時間軸，最近 6 小時`}
      >
        <rect x={0} y={0} width={WIDTH} height={HEIGHT} fill="#fff" />
        <text
          x={8}
          y={PAD_Y + LANE_H / 2 + 4}
          className="lane-label"
          data-testid="lane-label"
        >
          {channelLabel}
        </text>
        <rect
          x={LABEL_W}
          y={PAD_Y}
          width={plotW}
          height={LANE_H}
          className="lane-bg"
        />
        {ticks.map((tick) => (
          <g key={tick.t}>
            <line
              x1={tick.x}
              y1={PAD_Y}
              x2={tick.x}
              y2={PAD_Y + LANE_H}
              className="grid"
            />
            <text x={tick.x} y={AXIS_Y} textAnchor="middle" className="tick">
              {formatTaipeiClock(new Date(tick.t))}
            </text>
          </g>
        ))}
        {blocks.map(({ r, left, width }) => {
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
                y={PAD_Y + 6}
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
                  y={PAD_Y + LANE_H / 2 + 4}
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
