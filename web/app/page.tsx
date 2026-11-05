"use client";

import { useEffect, useState } from "react";
import { fetchChannels, type Channel } from "../lib/api";
import { defaultRecordingsWindow, formatTaipei } from "../lib/time";

export default function Home() {
  const [channels, setChannels] = useState<Channel[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [windowLabel, setWindowLabel] = useState("最近 6 小時");

  useEffect(() => {
    const w = defaultRecordingsWindow();
    setWindowLabel(
      `最近 6 小時（${formatTaipei(w.from)} ～ ${formatTaipei(w.to)}，台北時間）`,
    );
  }, []);

  useEffect(() => {
    let cancelled = false;
    fetchChannels()
      .then((items) => {
        if (!cancelled) setChannels(items);
      })
      .catch((e: unknown) => {
        if (!cancelled) {
          setError(e instanceof Error ? e.message : "載入失敗");
        }
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const channel = channels?.[0] ?? null;

  return (
    <main className="page">
      <header className="header">
        <h1>無線電通聯時間軸</h1>
        <p className="meta">視窗：{windowLabel}</p>
        {channel && (
          <p className="channel">
            頻道：{channel.name}
            {channel.frequency_mhz != null
              ? `（${channel.frequency_mhz} MHz）`
              : ""}
          </p>
        )}
        {channels && channels.length === 0 && (
          <p className="meta">目前沒有啟用中的頻道</p>
        )}
        {error && <p className="error">頻道載入失敗：{error}</p>}
      </header>
      <section className="timeline-slot" aria-label="時間軸">
        {/* TK-20 放入單泳道 Timeline */}
        <p className="placeholder">時間軸載入區</p>
      </section>
    </main>
  );
}
