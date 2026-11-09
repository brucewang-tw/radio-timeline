"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";
import {
  AdminApiError,
  createChannel,
  deleteChannel,
  fetchAdminChannels,
  updateChannel,
  type AdminChannel,
} from "../../../lib/adminApi";

type Draft = {
  channel_key: string;
  name: string;
  frequency_mhz: string;
  description: string;
  sort_order: string;
  is_active: boolean;
};

const EMPTY: Draft = {
  channel_key: "",
  name: "",
  frequency_mhz: "",
  description: "",
  sort_order: "0",
  is_active: true,
};

function toDraft(ch: AdminChannel): Draft {
  return {
    channel_key: ch.channel_key,
    name: ch.name,
    frequency_mhz: ch.frequency_mhz == null ? "" : String(ch.frequency_mhz),
    description: ch.description ?? "",
    sort_order: String(ch.sort_order),
    is_active: ch.is_active,
  };
}

function freqValue(raw: string): number | null {
  const trimmed = raw.trim();
  if (!trimmed) return null;
  return Number(trimmed);
}

export default function ChannelsPage() {
  const [items, setItems] = useState<AdminChannel[]>([]);
  const [drafts, setDrafts] = useState<Record<string, Draft>>({});
  const [creating, setCreating] = useState<Draft>(EMPTY);
  const [error, setError] = useState<string | null>(null);
  const [ok, setOk] = useState<string | null>(null);

  const load = useCallback(() => {
    fetchAdminChannels()
      .then((body) => {
        setItems(body.items);
        setDrafts(Object.fromEntries(body.items.map((ch) => [ch.channel_key, toDraft(ch)])));
      })
      .catch((err: unknown) => {
        setError(err instanceof Error ? err.message : "無法載入頻道");
      });
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  function setDraft(key: string, patch: Partial<Draft>) {
    setDrafts((prev) => ({ ...prev, [key]: { ...prev[key], ...patch } }));
  }

  async function onCreate(event: FormEvent) {
    event.preventDefault();
    setError(null);
    setOk(null);
    try {
      await createChannel({
        channel_key: creating.channel_key,
        name: creating.name,
        frequency_mhz: freqValue(creating.frequency_mhz),
        description: creating.description.trim() ? creating.description : null,
        sort_order: Number(creating.sort_order || "0"),
        is_active: creating.is_active,
      });
      setCreating(EMPTY);
      setOk("已建立頻道");
      load();
    } catch (err) {
      setError(err instanceof AdminApiError ? err.message : "建立失敗");
    }
  }

  async function onSave(original: AdminChannel) {
    const draft = drafts[original.channel_key];
    setError(null);
    setOk(null);
    try {
      await updateChannel(original.id, {
        channel_key: draft.channel_key,
        name: draft.name,
        frequency_mhz: freqValue(draft.frequency_mhz),
        description: draft.description.trim() ? draft.description : null,
        sort_order: Number(draft.sort_order || "0"),
        is_active: draft.is_active,
      });
      setOk("已儲存頻道");
      load();
    } catch (err) {
      setError(err instanceof AdminApiError ? err.message : "儲存失敗");
    }
  }

  async function onDelete(ch: AdminChannel) {
    if (!window.confirm(`確定刪除頻道「${ch.name}」？已有錄音時無法刪除，請改停用。`)) return;
    setError(null);
    setOk(null);
    try {
      await deleteChannel(ch.id);
      setOk("已刪除頻道");
      load();
    } catch (err) {
      setError(err instanceof AdminApiError ? err.message : "刪除失敗");
    }
  }

  return (
    <section>
      <h2>頻道</h2>
      {error ? (
        <p className="admin-error" data-testid="channel-error">
          {error}
        </p>
      ) : null}
      {ok ? (
        <p className="admin-ok" data-testid="channel-ok">
          {ok}
        </p>
      ) : null}
      <table className="admin-table" data-testid="channel-table">
        <thead>
          <tr>
            <th>代號</th>
            <th>名稱</th>
            <th>頻率</th>
            <th>說明</th>
            <th>排序</th>
            <th>啟用</th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          {items.map((ch) => {
            const draft = drafts[ch.channel_key] ?? toDraft(ch);
            return (
              <tr key={ch.channel_key} data-testid={`channel-row-${ch.channel_key}`}>
                <td>
                  <input
                    aria-label={`${ch.channel_key} 代號`}
                    data-testid={`channel-key-${ch.channel_key}`}
                    value={draft.channel_key}
                    onChange={(e) => setDraft(ch.channel_key, { channel_key: e.target.value })}
                  />
                </td>
                <td>
                  <input
                    aria-label={`${ch.channel_key} 名稱`}
                    data-testid={`channel-name-${ch.channel_key}`}
                    value={draft.name}
                    onChange={(e) => setDraft(ch.channel_key, { name: e.target.value })}
                  />
                </td>
                <td>
                  <input
                    aria-label={`${ch.channel_key} 頻率`}
                    value={draft.frequency_mhz}
                    onChange={(e) => setDraft(ch.channel_key, { frequency_mhz: e.target.value })}
                  />
                </td>
                <td>
                  <input
                    aria-label={`${ch.channel_key} 說明`}
                    value={draft.description}
                    onChange={(e) => setDraft(ch.channel_key, { description: e.target.value })}
                  />
                </td>
                <td>
                  <input
                    aria-label={`${ch.channel_key} 排序`}
                    value={draft.sort_order}
                    onChange={(e) => setDraft(ch.channel_key, { sort_order: e.target.value })}
                  />
                </td>
                <td>
                  <input
                    type="checkbox"
                    aria-label={`${ch.channel_key} 啟用`}
                    data-testid={`channel-active-${ch.channel_key}`}
                    checked={draft.is_active}
                    onChange={(e) => setDraft(ch.channel_key, { is_active: e.target.checked })}
                  />
                </td>
                <td>
                  <button type="button" data-testid={`channel-save-${ch.channel_key}`} onClick={() => onSave(ch)}>
                    儲存
                  </button>
                  <button type="button" className="danger" data-testid={`channel-delete-${ch.channel_key}`} onClick={() => onDelete(ch)}>
                    刪除
                  </button>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <h3>新增頻道</h3>
      <form className="admin-form" onSubmit={onCreate} data-testid="channel-create">
        <label>
          代號
          <input
            data-testid="channel-create-key"
            value={creating.channel_key}
            onChange={(e) => setCreating({ ...creating, channel_key: e.target.value })}
            required
          />
        </label>
        <label>
          名稱
          <input
            data-testid="channel-create-name"
            value={creating.name}
            onChange={(e) => setCreating({ ...creating, name: e.target.value })}
            required
          />
        </label>
        <label>
          頻率
          <input
            data-testid="channel-create-freq"
            value={creating.frequency_mhz}
            onChange={(e) => setCreating({ ...creating, frequency_mhz: e.target.value })}
          />
        </label>
        <label>
          排序
          <input
            data-testid="channel-create-sort"
            value={creating.sort_order}
            onChange={(e) => setCreating({ ...creating, sort_order: e.target.value })}
          />
        </label>
        <label>
          啟用
          <input
            type="checkbox"
            data-testid="channel-create-active"
            checked={creating.is_active}
            onChange={(e) => setCreating({ ...creating, is_active: e.target.checked })}
          />
        </label>
        <button type="submit" data-testid="channel-create-submit">
          建立
        </button>
      </form>
    </section>
  );
}
