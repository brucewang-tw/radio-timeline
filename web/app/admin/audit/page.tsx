"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";
import { AUDIT_ACTIONS, fetchAuditLogs, type AuditItem } from "../../../lib/adminApi";
import { formatTaipei, toUtcIso } from "../../../lib/time";

function taipeiLocalToUtc(local: string): string | undefined {
  if (!local || local.length < 16) return undefined;
  const normalized = local.length === 16 ? `${local}:00+08:00` : `${local}+08:00`;
  const date = new Date(normalized);
  if (Number.isNaN(date.getTime())) return undefined;
  return toUtcIso(date);
}

function summaryText(summary: Record<string, unknown>): string {
  if (summary && "from" in summary && "to" in summary) {
    return `${JSON.stringify(summary.from)} → ${JSON.stringify(summary.to)}`;
  }
  return JSON.stringify(summary);
}

export default function AuditPage() {
  const [action, setAction] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [page, setPage] = useState(1);
  const [total, setTotal] = useState(0);
  const [items, setItems] = useState<AuditItem[]>([]);
  const [error, setError] = useState<string | null>(null);
  const pageSize = 50;

  const load = useCallback(
    (nextPage: number, nextAction = action) => {
      fetchAuditLogs({
        action: nextAction || undefined,
        from: taipeiLocalToUtc(from),
        to: taipeiLocalToUtc(to),
        page: nextPage,
        pageSize,
      })
        .then((body) => {
          setItems(body.items);
          setTotal(body.total);
          setPage(body.page);
          setError(null);
        })
        .catch((err: unknown) => setError(err instanceof Error ? err.message : "無法載入"));
    },
    [action, from, to],
  );

  useEffect(() => {
    load(1);
  }, [load]);

  function apply(event: FormEvent) {
    event.preventDefault();
    load(1, action);
  }

  return (
    <section>
      <h2>操作紀錄</h2>
      {error ? (
        <p className="admin-error" data-testid="audit-error">
          {error}
        </p>
      ) : null}
      <form className="admin-toolbar" onSubmit={apply}>
        <label>
          動作
          <select
            data-testid="audit-action"
            value={action}
            onChange={(e) => setAction(e.target.value)}
          >
            {AUDIT_ACTIONS.map((item) => (
              <option key={item.value || "all"} value={item.value}>
                {item.label}
              </option>
            ))}
          </select>
        </label>
        <label>
          從（台北）
          <input
            type="datetime-local"
            data-testid="audit-from"
            value={from}
            onChange={(e) => setFrom(e.target.value)}
          />
        </label>
        <label>
          到（台北）
          <input
            type="datetime-local"
            data-testid="audit-to"
            value={to}
            onChange={(e) => setTo(e.target.value)}
          />
        </label>
        <button type="submit" data-testid="audit-apply">
          查詢
        </button>
      </form>
      <table className="admin-table" data-testid="audit-table">
        <thead>
          <tr>
            <th>時間（台北）</th>
            <th>操作者</th>
            <th>動作</th>
            <th>對象</th>
            <th>摘要</th>
          </tr>
        </thead>
        <tbody>
          {items.map((row) => (
            <tr key={row.id} data-testid="audit-row">
              <td>{formatTaipei(row.occurred_at)}</td>
              <td>{row.actor}</td>
              <td>{AUDIT_ACTIONS.find((item) => item.value === row.action)?.label ?? row.action}</td>
              <td>
                {row.target_type}
                {row.target_id ? `／${row.target_id}` : ""}
              </td>
              <td>{summaryText(row.summary)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="admin-pager">
        <button type="button" data-testid="audit-prev" disabled={page <= 1} onClick={() => load(page - 1)}>
          上一頁
        </button>
        <span data-testid="audit-page">
          第 {page} 頁，共 {total} 筆
        </span>
        <button
          type="button"
          data-testid="audit-next"
          disabled={page * pageSize >= total}
          onClick={() => load(page + 1)}
        >
          下一頁
        </button>
      </div>
    </section>
  );
}
