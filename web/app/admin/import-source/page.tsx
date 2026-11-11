"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import {
  AdminApiError,
  fetchImportSource,
  saveImportSource,
  type ImportSource,
} from "../../../lib/adminApi";
import { formatTaipei } from "../../../lib/time";

const SOURCE_LABEL: Record<string, string> = {
  db: "資料庫",
  env: "環境變數",
};

const JOB_STATUS: Record<string, string> = {
  running: "進行中",
  succeeded: "成功",
  partial: "部分失敗",
  failed: "失敗",
};

function explain(message: string): string {
  if (message.includes("import_roots")) {
    return "路徑無效：必須在允許基底內，而且是已存在、可讀的絕對目錄。越權、不存在或不可讀都不會儲存。";
  }
  if (message.includes("import_timezone")) {
    return "時區只能是 UTC 或 Asia/Taipei。";
  }
  return message;
}

function counts(root: ImportSource["roots"][number]): string {
  const c = root.last_job_counts;
  if (!c) return "—";
  return `看到 ${c.files_seen}、匯入 ${c.files_imported}、略過 ${c.files_skipped}、失敗 ${c.files_failed}`;
}

export default function ImportSourcePage() {
  const [saved, setSaved] = useState<ImportSource | null>(null);
  const [paths, setPaths] = useState<string[]>([""]);
  const [timezone, setTimezone] = useState("UTC");
  const [error, setError] = useState<string | null>(null);
  const [ok, setOk] = useState<string | null>(null);

  useEffect(() => {
    fetchImportSource()
      .then((body) => {
        setSaved(body);
        setPaths(body.import_roots.length ? body.import_roots : [""]);
        setTimezone(body.import_timezone);
      })
      .catch((err: unknown) => setError(err instanceof Error ? err.message : "無法載入"));
  }, []);

  function setPath(index: number, value: string) {
    setPaths(paths.map((item, i) => (i === index ? value : item)));
  }

  async function onSave() {
    setError(null);
    setOk(null);
    const importRoots = paths.map((item) => item.trim()).filter(Boolean);
    if (!importRoots.length) {
      setError("請至少填一個路徑。空白不會儲存。");
      return;
    }
    try {
      const body = await saveImportSource({
        import_roots: importRoots,
        import_timezone: timezone,
      });
      setSaved(body);
      setPaths(body.import_roots.length ? body.import_roots : [""]);
      setTimezone(body.import_timezone);
      setOk("已儲存錄音來源。這次沒有開始掃描。");
    } catch (err) {
      setError(explain(err instanceof AdminApiError ? err.message : "儲存失敗"));
    }
  }

  return (
    <section>
      <h2>錄音來源</h2>
      <p className="admin-note">
        時區只影響 airband 的新匯入，不會重算已經匯入的錄音。儲存後不會立刻掃描。
      </p>
      {error ? (
        <p className="admin-error" data-testid="source-error">
          {error}
        </p>
      ) : null}
      {ok ? (
        <p className="admin-ok" data-testid="source-ok">
          {ok}{" "}
          <Link href="/admin/imports" data-testid="source-go-import">
            前往手動觸發匯入
          </Link>
        </p>
      ) : null}
      {saved ? (
        <>
          <p data-testid="source-origin">
            目前路徑來源：{SOURCE_LABEL[saved.source] ?? saved.source}
            。目前時區：{saved.import_timezone}
          </p>
          <p data-testid="source-bases">允許基底：{saved.allowed_bases.join("、")}</p>
          <table className="admin-table" data-testid="source-table">
            <thead>
              <tr>
                <th>路徑</th>
                <th>存在</th>
                <th>可讀</th>
                <th>上次掃描（台北）</th>
                <th>狀態</th>
                <th>計數</th>
              </tr>
            </thead>
            <tbody>
              {saved.roots.map((root, index) => (
                <tr key={root.path} data-testid={`source-root-${index}`}>
                  <td>{root.path}</td>
                  <td>{root.exists ? "存在" : "不存在"}</td>
                  <td>{root.readable ? "可讀" : "不可讀"}</td>
                  <td>{root.last_scan_at ? formatTaipei(root.last_scan_at) : "—"}</td>
                  <td>{root.last_job_status ? JOB_STATUS[root.last_job_status] ?? root.last_job_status : "—"}</td>
                  <td>{counts(root)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      ) : null}
      <div className="source-paths">
        {paths.map((value, index) => (
          <label key={index} className="admin-form">
            路徑 {index + 1}
            <input
              data-testid={`source-path-${index}`}
              value={value}
              onChange={(e) => setPath(index, e.target.value)}
            />
            {paths.length > 1 ? (
              <button
                type="button"
                onClick={() => setPaths(paths.filter((_, i) => i !== index))}
              >
                移除
              </button>
            ) : null}
          </label>
        ))}
        <p>
          <button type="button" data-testid="source-add-path" onClick={() => setPaths([...paths, ""])}>
            新增路徑
          </button>
        </p>
      </div>
      <label className="admin-form">
        匯入時區
        <select
          data-testid="source-timezone"
          value={timezone}
          onChange={(e) => setTimezone(e.target.value)}
        >
          <option value="UTC">UTC</option>
          <option value="Asia/Taipei">Asia/Taipei</option>
        </select>
      </label>
      <p className="admin-note">只影響 airband 新匯入，不重算舊資料。</p>
      <button type="button" data-testid="source-save" onClick={() => void onSave()}>
        儲存
      </button>
    </section>
  );
}
