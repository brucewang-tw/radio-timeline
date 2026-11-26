"use client";

import { useEffect, useState } from "react";
import {
  AdminApiError,
  fetchOpenAlerts,
  fetchTranscriptionMetrics,
  sendAlertTest,
  type AlertEvent,
  type AlertTestResult,
  type TranscriptionMetrics,
} from "../../../lib/adminApi";
import { formatTaipei } from "../../../lib/time";

const LEVELS: Record<string, string> = {
  warn: "警告",
  error: "錯誤",
};

export default function OpsPage() {
  const [items, setItems] = useState<AlertEvent[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [results, setResults] = useState<AlertTestResult[] | null>(null);
  const [metrics, setMetrics] = useState<TranscriptionMetrics | null>(null);

  function load() {
    fetchOpenAlerts()
      .then((body) => {
        setItems(body.items);
        setError(null);
      })
      .catch((err: unknown) => {
        setError(err instanceof AdminApiError ? err.message : "無法載入告警");
      });
    fetchTranscriptionMetrics()
      .then((body) => {
        setMetrics(body);
      })
      .catch((err: unknown) => {
        setError(err instanceof AdminApiError ? err.message : "無法載入轉錄速度");
      });
  }

  useEffect(() => {
    load();
  }, []);

  async function onTest() {
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      const body = await sendAlertTest();
      setResults(body.results);
    } catch (err) {
      setError(err instanceof AdminApiError ? err.message : "測試通知失敗");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section>
      <h2>維運</h2>
      <section data-testid="ops-metrics">
        <h3>轉錄速度</h3>
        {metrics ? (
          <ul>
            <li data-testid="ops-rtf">
              RTF：{metrics.rtf === null ? "樣本不足" : metrics.rtf}
            </li>
            <li data-testid="ops-backlog">
              積壓：{metrics.backlog.pending} 筆，待轉{" "}
              {metrics.backlog.pending_audio_seconds} 秒，最舊等待{" "}
              {metrics.backlog.oldest_pending_age_s} 秒
            </li>
            <li data-testid="ops-keeping-up">
              {metrics.keeping_up === null
                ? "樣本不足，還看不出是否跟得上"
                : metrics.keeping_up
                  ? "跟得上錄音"
                  : "跟不上錄音"}
            </li>
          </ul>
        ) : (
          <p>載入轉錄速度…</p>
        )}
      </section>
      <p className="admin-note">未解除的告警。時間為台北時間。</p>
      {error ? (
        <p className="admin-error" data-testid="ops-error">
          {error}
        </p>
      ) : null}
      {items === null ? (
        <p>載入中…</p>
      ) : items.length === 0 ? (
        <p data-testid="ops-empty">目前沒有未解除的告警。</p>
      ) : (
        <table className="admin-table" data-testid="ops-alerts">
          <thead>
            <tr>
              <th>等級</th>
              <th>告警鍵</th>
              <th>說明</th>
              <th>時間</th>
            </tr>
          </thead>
          <tbody>
            {items.map((item) => (
              <tr key={item.alert_key}>
                <td>{LEVELS[item.level] ?? item.level}</td>
                <td>{item.alert_key}</td>
                <td>{item.message}</td>
                <td>{formatTaipei(item.first_at)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <button type="button" data-testid="ops-test" disabled={busy} onClick={onTest}>
        送測試通知
      </button>
      {results ? (
        <ul data-testid="ops-test-results">
          {results.map((item) => (
            <li key={item.channel}>
              {item.channel}：{item.ok ? "成功" : `失敗${item.error ? `（${item.error}）` : ""}`}
            </li>
          ))}
        </ul>
      ) : null}
    </section>
  );
}
