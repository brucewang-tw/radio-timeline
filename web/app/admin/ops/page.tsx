"use client";

import { useEffect, useState } from "react";
import {
  AdminApiError,
  fetchOpenAlerts,
  sendAlertTest,
  type AlertEvent,
  type AlertTestResult,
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

  function load() {
    fetchOpenAlerts()
      .then((body) => {
        setItems(body.items);
        setError(null);
      })
      .catch((err: unknown) => {
        setError(err instanceof AdminApiError ? err.message : "無法載入告警");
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
