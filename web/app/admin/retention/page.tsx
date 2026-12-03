"use client";

import { useEffect, useState, type FormEvent } from "react";
import {
  AdminApiError,
  fetchRetention,
  saveRetention,
  type CapacityEstimate,
  type Retention,
} from "../../../lib/adminApi";
import { formatTaipei } from "../../../lib/time";

function preview(estimate: CapacityEstimate, daysText: string, savedDays: number) {
  const parsed = /^-?\d+$/.test(daysText.trim()) ? Number(daysText.trim()) : null;
  const days = parsed !== null && parsed >= 1 && parsed <= 365 ? parsed : savedDays;
  if (!estimate.sample_sufficient) {
    return { days, insufficient: true as const, totalMb: 0, pct: null, over: false };
  }
  const totalMb = estimate.daily_mb * days;
  if (estimate.disk_total_bytes == null || estimate.disk_used_bytes == null) {
    return { days, insufficient: false as const, totalMb, pct: null, over: false };
  }
  const projected = estimate.disk_used_bytes - estimate.current_audio_bytes + totalMb * 1_000_000;
  const pct = (Math.max(0, projected) / estimate.disk_total_bytes) * 100;
  return { days, insufficient: false as const, totalMb, pct, over: pct >= 85 };
}

export default function RetentionPage() {
  const [current, setCurrent] = useState<Retention | null>(null);
  const [days, setDays] = useState("14");
  const [error, setError] = useState<string | null>(null);
  const [ok, setOk] = useState<string | null>(null);

  useEffect(() => {
    fetchRetention()
      .then((body) => {
        setCurrent(body);
        setDays(String(body.retention_days));
      })
      .catch((err: unknown) => setError(err instanceof Error ? err.message : "無法載入"));
  }, []);

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    setError(null);
    setOk(null);
    const numeric = /^-?\d+$/.test(days.trim()) ? Number(days.trim()) : days.trim();
    try {
      const saved = await saveRetention(numeric);
      setCurrent(saved);
      setDays(String(saved.retention_days));
      setOk("已更新保留天數");
    } catch (err) {
      setError(err instanceof AdminApiError ? err.message : "更新失敗");
    }
  }

  return (
    <section>
      <h2>保留天數</h2>
      <p className="admin-note" data-testid="retention-warning">
        調長保留天數無法救回已經清除的音訊。下次清除排程才會用新的天數判斷，不會追溯重算。
      </p>
      {error ? (
        <p className="admin-error" data-testid="retention-error">
          {error}
        </p>
      ) : null}
      {ok ? (
        <p className="admin-ok" data-testid="retention-ok">
          {ok}
        </p>
      ) : null}
      <form className="admin-form" onSubmit={onSubmit}>
        <label>
          保留天數（{current ? `${current.min}–${current.max}` : "1–365"}）
          <input
            data-testid="retention-days"
            value={days}
            onChange={(e) => setDays(e.target.value)}
          />
        </label>
        <button type="submit" data-testid="retention-save">
          儲存
        </button>
      </form>
      {current ? (
        <p data-testid="retention-meta">
          目前 {current.retention_days} 天
          {current.updated_by
            ? `，上次由 ${current.updated_by} 於 ${
                current.updated_at ? formatTaipei(current.updated_at) : "—"
              } 更新`
            : ""}
        </p>
      ) : null}
      {current ? (
        <CapacityPreview
          estimate={current.capacity_estimate}
          days={days}
          saved={current.retention_days}
        />
      ) : null}
    </section>
  );
}

function CapacityPreview({
  estimate,
  days,
  saved,
}: {
  estimate: CapacityEstimate;
  days: string;
  saved: number;
}) {
  const view = preview(estimate, days, saved);
  if (view.insufficient) {
    return <p data-testid="retention-capacity">樣本不足</p>;
  }
  const pct = view.pct === null ? "無法讀取磁碟" : `${view.pct.toFixed(1)}%`;
  return (
    <p data-testid="retention-capacity" className={view.over ? "admin-error" : undefined}>
      依目前資料，保留 {view.days} 天約 {view.totalMb.toFixed(2)} MB，推算磁碟占比 {pct}
      {view.over ? "，已達或超過 85%" : ""}
    </p>
  );
}
