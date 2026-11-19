"use client";

import { useEffect, useState } from "react";
import {
  AdminApiError,
  fetchTestData,
  purgeTestData,
  type TestDataCounts,
  type TestDataPurge,
} from "../../../lib/adminApi";

const PHRASE = "DELETE-TEST-DATA";

const LABELS: { key: keyof TestDataCounts; label: string }[] = [
  { key: "recordings", label: "測試錄音" },
  { key: "transcriptions", label: "逐字稿" },
  { key: "segments", label: "句子" },
  { key: "audio_files", label: "儲存音檔" },
  { key: "channels_deletable", label: "可刪測試頻道" },
];

function emptyCounts(counts: TestDataCounts): boolean {
  return LABELS.every((item) => counts[item.key] === 0);
}

function explain(err: AdminApiError): string {
  if (err.status === 400) return err.message || "確認字串不正確，沒有刪除任何資料";
  if (err.status === 401) return "未驗證，沒有刪除任何資料";
  if (err.status === 500) return err.message || "伺服器錯誤，沒有完成刪除";
  return err.message || `刪除失敗（HTTP ${err.status}）`;
}

function hideIds(path: string): string {
  return path.replace(
    /[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/gi,
    "…",
  );
}

export default function TestDataPage() {
  const [counts, setCounts] = useState<TestDataCounts | null>(null);
  const [phrase, setPhrase] = useState("");
  const [open, setOpen] = useState(false);
  const [result, setResult] = useState<TestDataPurge | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  function load() {
    fetchTestData()
      .then((body) => {
        setCounts(body);
        setError(null);
      })
      .catch((err: unknown) => {
        setError(err instanceof AdminApiError ? explain(err) : "無法載入測試資料筆數");
      });
  }

  useEffect(() => {
    load();
  }, []);

  const nothing = counts !== null && emptyCounts(counts);

  async function onPurge() {
    if (phrase !== PHRASE || nothing || busy) return;
    setBusy(true);
    setError(null);
    try {
      const deleted = await purgeTestData();
      setResult(deleted);
      setOpen(false);
      setPhrase("");
      const next = await fetchTestData();
      setCounts(next);
    } catch (err) {
      setError(err instanceof AdminApiError ? explain(err) : "刪除失敗");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section>
      <h2>測試資料</h2>
      <p className="admin-note">
        只刪除標記為測試的錄音、逐字稿、句子，以及儲存區裡的對應音檔。真實資料與匯入目錄原檔不會刪。
        測試頻道要等裡面已經沒有任何錄音才會刪除。
      </p>
      {error ? (
        <p className="admin-error" data-testid="test-data-error">
          {error}
        </p>
      ) : null}
      {counts ? (
        <ul data-testid="test-data-counts">
          {LABELS.map((item) => (
            <li key={item.key}>
              {item.label}：{counts[item.key]}
            </li>
          ))}
        </ul>
      ) : (
        <p>載入中…</p>
      )}
      {nothing ? (
        <p data-testid="test-data-empty">目前沒有測試資料。</p>
      ) : null}
      <button
        type="button"
        className="danger"
        data-testid="test-data-open"
        disabled={nothing || busy || counts === null}
        onClick={() => {
          setOpen(true);
          setPhrase("");
          setError(null);
        }}
      >
        一鍵刪除測試資料
      </button>
      {open ? (
        <div className="admin-note" data-testid="test-data-dialog">
          <p>請輸入 DELETE-TEST-DATA 才能刪除。送出後無法復原。</p>
          <label>
            確認字串
            <input
              data-testid="test-data-phrase"
              value={phrase}
              onChange={(e) => setPhrase(e.target.value)}
              autoComplete="off"
            />
          </label>
          <button
            type="button"
            className="danger"
            data-testid="test-data-go"
            disabled={phrase !== PHRASE || busy}
            onClick={() => void onPurge()}
          >
            送出刪除
          </button>
          <button type="button" data-testid="test-data-cancel" onClick={() => setOpen(false)}>
            取消
          </button>
        </div>
      ) : null}
      {result ? (
        <div data-testid="test-data-result">
          <p>
            已刪除測試錄音 {result.recordings}、逐字稿 {result.transcriptions}、句子 {result.segments}
            、儲存音檔 {result.audio_files}、測試頻道 {result.channels_deletable}。
          </p>
          {result.file_errors.length > 0 ? (
            <ul data-testid="test-data-file-errors">
              {result.file_errors.map((item, index) => (
                <li key={index}>
                  音檔刪除失敗：{hideIds(item.path)}（{item.message}）
                </li>
              ))}
            </ul>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}
