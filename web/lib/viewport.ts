/** F-003 縮放與區間選取的視窗狀態（TK-28）。所有時間以 epoch ms（UTC）計。 */

export const MIN_SPAN_MS = 15 * 60 * 1000;
export const MAX_SPAN_MS = 24 * 60 * 60 * 1000;
/** API 查詢跨度上限（不可更動，僅用於前端提示） */
export const MAX_QUERY_SPAN_MS = 7 * 24 * 60 * 60 * 1000;

/** 縮放階梯：15 分 → 24 小時 */
export const ZOOM_LEVELS_MS = [15, 30, 60, 120, 180, 360, 720, 1440].map(
  (m) => m * 60 * 1000,
);

export type Viewport = { fromMs: number; toMs: number };

const sec = (ms: number) => Math.floor(ms / 1000) * 1000;

export function spanOf(v: Viewport): number {
  return v.toMs - v.fromMs;
}

/** 以 anchorMs 為固定點，把跨度改為 newSpan（夾在 15 分～24 小時）。 */
export function zoomTo(v: Viewport, newSpan: number, anchorMs?: number): Viewport {
  const span = Math.min(MAX_SPAN_MS, Math.max(MIN_SPAN_MS, newSpan));
  const cur = spanOf(v);
  const anchor = anchorMs ?? v.fromMs + cur / 2;
  const ratio = cur > 0 ? (anchor - v.fromMs) / cur : 0.5;
  const fromMs = sec(anchor - span * ratio);
  return { fromMs, toMs: fromMs + span };
}

/** 依縮放階梯放大（dir=-1）或縮小（dir=+1）一級。 */
export function zoomStep(v: Viewport, dir: 1 | -1, anchorMs?: number): Viewport {
  const cur = spanOf(v);
  let next: number;
  if (dir < 0) {
    const smaller = ZOOM_LEVELS_MS.filter((l) => l < cur - 1000);
    next = smaller.length ? smaller[smaller.length - 1] : MIN_SPAN_MS;
  } else {
    const larger = ZOOM_LEVELS_MS.find((l) => l > cur + 1000);
    next = larger ?? MAX_SPAN_MS;
  }
  return zoomTo(v, next, anchorMs);
}

/** 拖曳選取 → 新視窗；不足 15 分鐘時以中點擴為 15 分鐘，超過 24 小時以中點縮為 24 小時。 */
export function selectRange(aMs: number, bMs: number): Viewport {
  const lo = Math.min(aMs, bMs);
  const hi = Math.max(aMs, bMs);
  const span = hi - lo;
  if (span >= MIN_SPAN_MS && span <= MAX_SPAN_MS) return { fromMs: sec(lo), toMs: sec(hi) };
  return zoomTo({ fromMs: lo, toMs: hi }, span, lo + span / 2);
}

/** 查詢跨度檢查：超過 7 天回傳提示文字（API 上限），否則 null。 */
export function spanLimitMessage(v: Viewport): string | null {
  return spanOf(v) > MAX_QUERY_SPAN_MS ? "查詢跨度不可超過 7 天，請縮小範圍" : null;
}

export function formatSpan(ms: number): string {
  const m = Math.round(ms / 60000);
  if (m < 60) return `${m} 分鐘`;
  const h = m / 60;
  return Number.isInteger(h) ? `${h} 小時` : `${h.toFixed(1)} 小時`;
}
