/** 顯示時區與時間工具（Spec：DB/API 一律 UTC；前端顯示 Asia/Taipei）。 */

export const DISPLAY_TZ = "Asia/Taipei";

const DEFAULT_WINDOW_MS = 6 * 60 * 60 * 1000;

export function parseUtc(iso: string): Date {
  return new Date(iso);
}

export function toUtcIso(date: Date): string {
  return date.toISOString().replace(/\.\d{3}Z$/, "Z");
}

/** 將 UTC ISO 或 Date 格式化為台北時間字串。 */
export function formatTaipei(
  isoOrDate: string | Date,
  options: Intl.DateTimeFormatOptions = {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  },
): string {
  const d = typeof isoOrDate === "string" ? parseUtc(isoOrDate) : isoOrDate;
  return new Intl.DateTimeFormat("zh-TW", { ...options, timeZone: DISPLAY_TZ }).format(d);
}

/** 只顯示時：分（台北）。 */
export function formatTaipeiClock(isoOrDate: string | Date): string {
  return formatTaipei(isoOrDate, {
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
}

/** 預設查詢視窗：最近 6 小時（F-001／T-002）。 */
export function defaultRecordingsWindow(now: Date = new Date()): {
  from: string;
  to: string;
} {
  const to = new Date(now);
  to.setMilliseconds(0);
  const from = new Date(to.getTime() - DEFAULT_WINDOW_MS);
  return { from: toUtcIso(from), to: toUtcIso(to) };
}

/** 今天（台北）的 YYYY-MM-DD。 */
export function taipeiToday(now: Date = new Date()): string {
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: DISPLAY_TZ,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(now);
}

/** 台北某日 00:00～隔日 00:00 轉 UTC 視窗（台北固定 UTC+8，無日光節約）。 */
export function taipeiDayWindow(date: string): { from: string; to: string } {
  const start = Date.parse(`${date}T00:00:00+08:00`);
  return {
    from: toUtcIso(new Date(start)),
    to: toUtcIso(new Date(start + 24 * 60 * 60 * 1000)),
  };
}
