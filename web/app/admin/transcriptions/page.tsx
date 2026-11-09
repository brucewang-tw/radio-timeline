"use client";

import { useEffect, useState } from "react";
import {
  fetchChannels,
  fetchRecordings,
  fetchTranscription,
  type Channel,
  type Recording,
  type Segment,
} from "../../../lib/api";
import { AdminApiError, patchSegment, retryTranscription } from "../../../lib/adminApi";
import { formatTaipei, toUtcIso } from "../../../lib/time";

type Row = Recording & {
  transcription_id?: string;
  transcription_status?: string;
};

export default function TranscriptionsPage() {
  const [channels, setChannels] = useState<Channel[]>([]);
  const [rows, setRows] = useState<Row[]>([]);
  const [selected, setSelected] = useState<Row | null>(null);
  const [segments, setSegments] = useState<Segment[]>([]);
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [fullText, setFullText] = useState("");
  const [editedAt, setEditedAt] = useState<string | null>(null);
  const [confirmStep, setConfirmStep] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [ok, setOk] = useState<string | null>(null);

  useEffect(() => {
    const to = new Date();
    const from = new Date(to.getTime() - 24 * 60 * 60 * 1000);
    Promise.all([
      fetchChannels(),
      fetchRecordings({ from: toUtcIso(from), to: toUtcIso(to) }),
    ])
      .then(([chs, recs]) => {
        setChannels(chs);
        setRows(recs.items as Row[]);
      })
      .catch((err: unknown) => setError(err instanceof Error ? err.message : "無法載入"));
  }, []);

  function channelName(id: string): string {
    return channels.find((ch) => ch.id === id)?.name ?? "未知頻道";
  }

  async function openRow(row: Row) {
    setSelected(row);
    setError(null);
    setOk(null);
    setConfirmStep(0);
    if (!row.has_transcription) {
      setSegments([]);
      setDrafts({});
      setFullText("");
      setEditedAt(null);
      return;
    }
    try {
      const tx = await fetchTranscription(row.id);
      const extra = tx as typeof tx & { transcription_id?: string };
      if (extra.transcription_id) {
        setSelected({ ...row, transcription_id: extra.transcription_id });
      }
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
    try {
      const saved = await patchSegment(seg.id, drafts[seg.id] ?? "");
      if (!selected) return;
      const tx = await fetchTranscription(selected.id);
      setSegments(tx.segments);
      setDrafts(Object.fromEntries(tx.segments.map((item) => [item.id, item.text])));
      setFullText(tx.full_text ?? "");
      setEditedAt(tx.edited_at);
      setOk(`已更新句子：${saved.text}`);
    } catch (err) {
      setError(err instanceof AdminApiError ? err.message : "儲存失敗");
    }
  }

  async function runRetry(row?: Row) {
    const target = row ?? selected;
    if (!target?.transcription_id) return;
    setError(null);
    setOk(null);
    try {
      const result = await retryTranscription(target.transcription_id);
      setConfirmStep(0);
      setOk(`已重試，狀態 ${result.status}，次數 ${result.retry_count}`);
    } catch (err) {
      setConfirmStep(0);
      setError(err instanceof AdminApiError ? err.message : "重試失敗");
    }
  }

  function askRetry(row: Row) {
    setSelected(row);
    setError(null);
    const completed = row.has_transcription || row.transcription_status === "completed";
    if (!completed) {
      void runRetry(row);
      return;
    }
    setConfirmStep(1);
  }

  return (
    <section>
      <h2>轉錄</h2>
      <p className="admin-note" data-testid="tx-gap">
        列出最近 24 小時、公開時間軸上看得到的錄音。已轉錄的可以改句子。
      </p>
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
            <th>內容</th>
            <th>狀態</th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row, index) => (
            <tr key={row.id} data-testid={`tx-row-${index}`}>
              <td>{channelName(row.channel_id)}</td>
              <td>{formatTaipei(row.started_at)}</td>
              <td>{row.preview || "（無預覽）"}</td>
              <td>{row.has_transcription ? "已轉錄" : row.transcription_status === "processing" ? "處理中" : "未完成"}</td>
              <td>
                <button type="button" data-testid={`tx-open-${index}`} onClick={() => openRow(row)}>
                  開啟
                </button>
                {row.transcription_id ? (
                  <button type="button" data-testid={`tx-retry-${index}`} onClick={() => askRetry(row)}>
                    {row.has_transcription ? "重新轉錄" : "重試"}
                  </button>
                ) : null}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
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
      {selected?.has_transcription ? (
        <div data-testid="tx-detail">
          <h3>
            {channelName(selected.channel_id)} {formatTaipei(selected.started_at)}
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
