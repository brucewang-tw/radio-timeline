/** 前台輪詢 hook（F-015／TK-30）：固定間隔呼叫 callback；失敗由呼叫端處理並下次再試。 */

import { useEffect, useRef } from "react";

/** Spec／Q-06：每 10 分鐘。 */
export const DEFAULT_POLL_MS = 10 * 60 * 1000;

declare global {
  interface Window {
    /** 測試用覆寫輪詢間隔（毫秒）；正式環境勿設定。 */
    __RADIO_POLL_MS__?: number;
  }
}

/** 正式 10 分鐘；e2e 可透過 window.__RADIO_POLL_MS__ 縮短。 */
export function resolvePollMs(): number {
  if (typeof window !== "undefined") {
    const w = window.__RADIO_POLL_MS__;
    if (typeof w === "number" && Number.isFinite(w) && w > 0) return w;
  }
  return DEFAULT_POLL_MS;
}

/**
 * 每隔 intervalMs 呼叫一次 callback。
 * - enabled=false 時不啟動
 * - 前一次尚未結束則跳過本輪（避免重疊）
 * - 卸載時清掉 timer
 */
export function usePolling(
  callback: () => void | Promise<void>,
  intervalMs: number,
  enabled = true,
): void {
  const cbRef = useRef(callback);
  cbRef.current = callback;
  const busyRef = useRef(false);

  useEffect(() => {
    if (!enabled || !(intervalMs > 0)) return;
    const tick = () => {
      if (busyRef.current) return;
      busyRef.current = true;
      Promise.resolve()
        .then(() => cbRef.current())
        .catch(() => {
          /* 錯誤由 callback 內部處理；此處吞掉以免中斷 interval */
        })
        .finally(() => {
          busyRef.current = false;
        });
    };
    const id = window.setInterval(tick, intervalMs);
    return () => {
      window.clearInterval(id);
    };
  }, [intervalMs, enabled]);
}
