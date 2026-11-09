"use client";

import { useCallback, useEffect, useState } from "react";
import {
  AdminApiError,
  fetchImportJobs,
  triggerImport,
  type ImportJob,
} from "../../../lib/adminApi";
import { formatTaipei } from "../../../lib/time";

const STATUS: Record<string, string> = {
  running: "進行中",
  succeeded: "成功",
  partial: "部分失敗",
  failed: "失敗",
};

export default function ImportsPage() {
  const [items, setItems] = useState<ImportJob[]>([]);
  const [page, setPage] = useState(1);
  const [total, setTotal] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [ok, setOk] = useState<string | null>(null);
  const pageSize = 50;

  const load = useCallback((nextPage: number) => {
    fetchImportJobs(nextPage, pageSize)
      .then((body) => {
        setItems(body.items);
        setTotal(body.total);
        setPage(body.page);
      })
      .catch((err: unknown) => setError(err instanceof Error ? err.message : "無法載入"));
  }, []);

  useEffect(() => {
    load(1);
  }, [load]);

  async function onTrigger() {
    setError(null);
    setOk(null);
    try {
      const job = await triggerImport();
      setOk(`已觸發匯入（${STATUS[job.status] ?? job.status}）`);
      load(1);
    } catch (err) {
      setError(err instanceof AdminApiError ? err.message : "觸發失敗");
    }
  }

  return (
    <section>
      <h2>匯入紀錄</h2>
      {error ? (
        <p className="admin-error" data-testid="import-error">
          {error}
        </p>
      ) : null}
      {ok ? (
        <p className="admin-ok" data-testid="import-ok">
          {ok}
        </p>
      ) : null}
      <p>
        <button type="button" data-testid="import-trigger" onClick={onTrigger}>
          立即掃描
        </button>
      </p>
      <table className="admin-table" data-testid="import-table">
        <thead>
          <tr>
            <th>開始（台北）</th>
            <th>結束（台北）</th>
            <th>觸發</th>
            <th>狀態</th>
            <th>看到</th>
            <th>匯入</th>
            <th>略過</th>
            <th>失敗</th>
          </tr>
        </thead>
        <tbody>
          {items.map((job, index) => (
            <tr key={job.id} data-testid={`import-row-${index}`}>
              <td>{job.started_at ? formatTaipei(job.started_at) : "—"}</td>
              <td>{job.finished_at ? formatTaipei(job.finished_at) : "—"}</td>
              <td>{job.trigger === "manual" ? "手動" : "排程"}</td>
              <td>{STATUS[job.status] ?? job.status}</td>
              <td>{job.files_seen}</td>
              <td>{job.files_imported}</td>
              <td>{job.files_skipped}</td>
              <td>{job.files_failed}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="admin-pager">
        <button type="button" disabled={page <= 1} onClick={() => load(page - 1)}>
          上一頁
        </button>
        <span data-testid="import-page">
          第 {page} 頁，共 {total} 筆
        </span>
        <button
          type="button"
          data-testid="import-next"
          disabled={page * pageSize >= total}
          onClick={() => load(page + 1)}
        >
          下一頁
        </button>
      </div>
    </section>
  );
}
