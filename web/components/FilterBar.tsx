"use client";

import type { Channel } from "../lib/api";

export type FilterBarProps = {
  channels: Channel[];
  /** 已選取頻道 id */
  selectedChannelIds: string[];
  /** 選取的日期（台北時間 YYYY-MM-DD）；null = 「最近 6 小時」模式 */
  date: string | null;
  /** 日期輸入框顯示值（預設今天） */
  dateValue: string;
  onDateChange: (date: string) => void;
  onRecent: () => void;
  onChannelsChange: (ids: string[]) => void;
};

/**
 * F-004 篩選列（TK-29）：日期選擇（預設今天）、「最近 6 小時」快捷、頻道多選。
 * 不提供搜尋（T-007）。
 */
export default function FilterBar({
  channels,
  selectedChannelIds,
  date,
  dateValue,
  onDateChange,
  onRecent,
  onChannelsChange,
}: FilterBarProps) {
  const sel = new Set(selectedChannelIds);
  const toggle = (id: string) => {
    const next = new Set(sel);
    if (next.has(id)) next.delete(id);
    else next.add(id);
    onChannelsChange(channels.filter((c) => next.has(c.id)).map((c) => c.id));
  };
  return (
    <div className="filter-bar" data-testid="filter-bar">
      <label className="filter-date">
        日期
        <input
          type="date"
          data-testid="filter-date"
          value={dateValue}
          onChange={(e) => e.target.value && onDateChange(e.target.value)}
        />
      </label>
      <button
        type="button"
        data-testid="filter-recent"
        className={date === null ? "active" : undefined}
        onClick={onRecent}
      >
        最近 6 小時
      </button>
      <fieldset className="filter-channels" data-testid="filter-channels">
        <legend>頻道</legend>
        {channels.map((c) => (
          <label key={c.id}>
            <input
              type="checkbox"
              data-testid={`filter-channel-${c.channel_key}`}
              checked={sel.has(c.id)}
              onChange={() => toggle(c.id)}
            />
            {c.name}
          </label>
        ))}
        <button
          type="button"
          data-testid="filter-all"
          onClick={() => onChannelsChange(channels.map((c) => c.id))}
        >
          全選
        </button>
      </fieldset>
    </div>
  );
}
