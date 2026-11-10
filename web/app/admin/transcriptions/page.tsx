"use client";

import { useEffect, useState } from "react";
import { fetchTranscription, type Segment } from "../../../lib/api";
import {
  AdminApiError,
  fetchAdminTranscriptions,
  patchSegment,
  retryTranscription,
  type AdminTranscription,
} from "../../../lib/adminApi";
import { formatTaipei } from "../../../lib/time";

const PAGE_SIZE = 50;

const STATUS_LABEL: Record<string, string> = {
  pending: "等待中",
  processing: "處理中",
  completed: "已完成",
  failed: "失敗",
  retry_wait: "等待重試",
};

const FILTERS: { value: string; label: string }[] = [
  { value: "failed", label: "失敗" },
  { value: "pending", label: "等待中" },
  { value: "processing", label: "處理中" },
  { value: "completed", label: "已完成" },
  { value: "", label: "全部" },
];

function durationLabel(ms: number): string {
  const sec = Math.max(0, Math.round(ms / 1000));
  const minutes = Math.floor(sec / 60);
  const rest = sec % 60;
  if (minutes === 0) return `${rest} 秒`;
  return rest === 0 ? `${minutes} 分` : `${minutes} 分 ${rest} 秒`;
}

export default function TranscriptionsPage() {
  const [status, setStatus] = useState("failed");
  const [page, setPage] = useState(1);
  const [total, setTotal] = useState(0);
  const [rows, setRows] = useState<AdminTranscription[]>([]);
  const [selected, setSelected] = useState<AdminTranscription | null>(null);
  const [segments, setSegments] = useState<Segment[]>([]);
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [fullText, setFullText] = useState("");
  const [editedAt, setEditedAt] = useState<string | null>(null);
  const [confirmStep, setConfirmStep] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [ok, setOk] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    fetchAdminTranscriptions({ status: status || undefined, page, pageSize: PAGE_SIZE })
      .then((data) => {
        if (cancelled) return;
        setRows(data.items);
        setTotal(data.total);
      })
      .catch((err: unknown) => {
        if (!cancelled) setError(err instanceof Error ? err.message : "無法載入");
      });
    return () => {
      cancelled = true;
    };
  }, [status, page]);

  function changeStatus(value: string) {
    setStatus(value);
    setPage(1);
    setSelected(null);
    setSegments([]);
    setConfirmStep(0);
    setError(null);
  }

  async function reload() {
    const data = await fetchAdminTranscriptions({
      status: status || undefined,
      page,
      pageSize: PAGE_SIZE,
    });
    setRows(data.items);
    setTotal(data.total);
  }

  async function openRow(row: AdminTranscription) {
    setSelected(row);
    setError(null);
    setOk(null);
    setConfirmStep(0);
    if (row.status !== "completed") {
      setSegments([]);
      setDrafts({});
      setFullText("");
      setEditedAt(row.edited_at);
      return;
    }
    try {
      const tx = await fetchTranscription(row.recording.id);
      setSegments(tx.segments);
      setDrafts(Object.fromEntries(tx.segments.map((seg) => [seg.id, seg.text])));
      setFullText(tx.full_text ?? "");
      setEditedAt(tx.edited_at);
    } catch (err) {
      setError(err instanceof Error ? err.message : "無法載入逐字稿");
    }
  }

  async function saveSegment(seg: Segment) {
    setError(null);
    setOk(null);
    if (!selected) return;
    try {
      const saved = await patchSegment(seg.id, drafts[seg.id] ?? "");
      const tx = await fetchTranscription(selected.recording.id);
      setSegments(tx.segments);
      setDrafts(Object.fromEntries(tx.segments.map((item) => [item.id, item.text])));
      setFullText(tx.full_text ?? "");
      setEditedAt(tx.edited_at);
      setOk(`已更新句子：${saved.text}`);
    } catch (err) {
      setError(err instanceof AdminApiError ? err.message : "儲存失敗");
    }
  }

  async function runRetry(row?: AdminTranscription) {
    const target = row ?? selected;
    if (!target) return;
    setError(null);
    setOk(null);
    try {
      const result = await retryTranscription(target.id);
      setConfirmStep(0);
      setOk(`已重試，狀態 ${result.status}，次數 ${result.retry_count}`);
      await reload();
    } catch (err) {
      setConfirmStep(0);
      setError(err instanceof AdminApiError ? err.message : "重試失敗");
    }
  }

  function askRetry(row: AdminTranscription) {
    setSelected(row);
    setError(null);
    if (row.status !== "completed") {
      void runRetry(row);
      return;
    }
    setConfirmStep(1);
  }

  const pageCount = Math.max(1, Math.ceil(total / PAGE_SIZE));

  return (
    <section>
      <h2>轉錄</h2>
      <p className="admin-note">
        預設列出失敗的轉錄。已完成的可以改句子；重新轉錄會覆寫目前逐字稿與人工修改。
      </p>
      <div className="admin-toolbar">
        <label>
          狀態
          <select
            data-testid="tx-status"
            value={status}
            onChange={(e) => changeStatus(e.target.value)}
          >
            {FILTERS.map((item) => (
              <option key={item.value || "all"} value={item.value}>
                {item.label}
              </option>
            ))}
          </select>
        </label>
      </div>
      {error ? (
        <p className="admin-error" data-testid="tx-error">
          {error}
        </p>
      ) : null}
      {ok ? (
        <p className="admin-ok" data-testid="tx-ok">
          {ok}
        </p>
      ) : null}
      <table className="admin-table" data-testid="tx-table">
        <thead>
          <tr>
            <th>頻道</th>
            <th>開始（台北）</th>
            <th>長度</th>
            <th>狀態</th>
            <th>次數</th>
            <th>錯誤</th>
            <th>更新（台北）</th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row, index) => (
            <tr key={row.id} data-testid={`tx-row-${index}`}>
              <td>
                {row.recording.channel_name}（{row.recording.channel_key}）
              </td>
              <td>{formatTaipei(row.recording.started_at)}</td>
              <td>{durationLabel(row.recording.duration_ms)}</td>
              <td>{STATUS_LABEL[row.status] ?? row.status}</td>
              <td>{row.retry_count}</td>
              <td>{row.last_error || "—"}</td>
              <td>{row.updated_at ? formatTaipei(row.updated_at) : "—"}</td>
              <td>
                {row.status === "completed" ? (
                  <button type="button" data-testid={`tx-open-${index}`} onClick={() => openRow(row)}>
                    開啟
                  </button>
                ) : null}
                <button type="button" data-testid={`tx-retry-${index}`} onClick={() => askRetry(row)}>
                  {row.status === "completed" ? "重新轉錄" : "重試"}
                </button>
              </td>
            </tr>
          ))}
          {rows.length === 0 ? (
            <tr>
              <td colSpan={8}>沒有符合的轉錄</td>
            </tr>
          ) : null}
        </tbody>
      </table>
      <p className="admin-note" data-testid="tx-page">
        第 {page} / {pageCount} 頁，共 {total} 筆
        {page > 1 ? (
          <button type="button" onClick={() => setPage(page - 1)}>
            上一頁
          </button>
        ) : null}
        {page < pageCount ? (
          <button type="button" onClick={() => setPage(page + 1)}>
            下一頁
          </button>
        ) : null}
      </p>
      {confirmStep === 1 ? (
        <p className="admin-note" data-testid="retry-confirm-1">
          重新轉錄會覆寫目前逐字稿與人工修改。
          <button type="button" data-testid="retry-next" onClick={() => setConfirmStep(2)}>
            繼續
          </button>
        </p>
      ) : null}
      {confirmStep === 2 ? (
        <p className="admin-note" data-testid="retry-confirm-2">
          請再確認一次：這會清掉人工修改。
          <button type="button" data-testid="retry-go" onClick={() => void runRetry()}>
            確定重新轉錄
          </button>
        </p>
      ) : null}
      {selected?.status === "completed" && segments.length > 0 ? (
        <div data-testid="tx-detail">
          <h3>
            {selected.recording.channel_name} {formatTaipei(selected.recording.started_at)}
          </h3>
          {segments.map((seg) => (
            <div key={seg.id} className="admin-form">
              <label>
                第 {seg.sequence + 1} 句
                <textarea
                  data-testid={`segment-text-${seg.sequence}`}
                  value={drafts[seg.id] ?? ""}
                  onChange={(e) => setDrafts({ ...drafts, [seg.id]: e.target.value })}
                />
              </label>
              <button type="button" data-testid={`segment-save-${seg.sequence}`} onClick={() => saveSegment(seg)}>
                儲存句子
              </button>
            </div>
          ))}
          <p data-testid="tx-full-text">{fullText || "（空）"}</p>
          <p data-testid="tx-edited-at">{editedAt ? `最後修改 ${formatTaipei(editedAt)}` : "尚未人工修改"}</p>
        </div>
      ) : null}
    </section>
  );
}
