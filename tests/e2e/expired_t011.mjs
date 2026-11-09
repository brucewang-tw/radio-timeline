// TK-40 / T-011：410 時顯示「音訊已過期」，逐字稿仍可讀，氣泡為過期樣式。
// 泳道維持 100px、氣泡 26px。用法：
//   BASE=http://127.0.0.1:3100 node tests/e2e/expired_t011.mjs
import { chromium } from "playwright";

const B = process.env.BASE ?? "http://127.0.0.1:3100";
const now = Date.now();
const iso = (ms) => new Date(Math.floor(ms / 1000) * 1000).toISOString().replace(".000Z", "Z");
const channels = [
  { id: "c1", channel_key: "145mhz", name: "緊急頻道", frequency_mhz: 145, sort_order: 1 },
];
const rec = (id, agoSec, extra) => ({
  id,
  channel_id: "c1",
  started_at: iso(now - agoSec * 1000),
  ended_at: iso(now - agoSec * 1000 + 20000),
  duration_ms: 20000,
  audio_present: true,
  has_transcription: true,
  preview: "塔台你好",
  ...extra,
});
const items = [
  rec("expired1", 3600, { audio_present: false, preview: "已清除的句子" }),
  rec("late1", 2400, { preview: "晚到的句子" }),
  rec("live1", 1200, { preview: "仍可播放" }),
];
const text = {
  expired1: "已清除的句子",
  late1: "晚到的句子",
  live1: "仍可播放",
};

const b = await chromium.launch({ executablePath: process.env.CHROME ?? "/usr/bin/google-chrome" });
const p = await b.newPage({ viewport: { width: 1280, height: 800 } });
const fails = [];
await p.route("**/api/channels", (r) => r.fulfill({ json: { items: channels } }));
await p.route("**/api/recordings?**", (r) =>
  r.fulfill({ json: { from: iso(now - 6 * 3600000), to: iso(now), items } }));
await p.route("**/api/recordings/*/transcription", (r) => {
  const id = r.request().url().split("/")[5];
  r.fulfill({
    json: {
      recording_id: id,
      status: "completed",
      full_text: text[id] ?? "",
      edited_at: null,
      segments: [{ id: `${id}-s0`, sequence: 0, start_ms: 0, end_ms: 2000, text: text[id] ?? "" }],
    },
  });
});
await p.route("**/api/recordings/*/audio", (r) => {
  const id = r.request().url().split("/")[5];
  if (id === "live1") {
    return r.fulfill({ status: 200, headers: { "content-type": "audio/mpeg" }, body: "" });
  }
  return r.fulfill({
    status: 410,
    contentType: "application/json",
    body: JSON.stringify({ error: { code: "AUDIO_EXPIRED", message: "音訊已清除", details: {} } }),
  });
});

await p.goto(B + "/", { waitUntil: "networkidle" });
const laneH = await p.locator('[data-testid="lane-plot"]').first().evaluate((el) => el.getBoundingClientRect().height);
if (Math.abs(laneH - 100) > 1) fails.push("lane height " + laneH);
const bubbleH = await p.locator('[data-testid="recording-live1"]').evaluate((el) => el.getBoundingClientRect().height);
if (Math.abs(bubbleH - 26) > 1.5) fails.push("bubble height " + bubbleH);

const expiredClass = await p.locator('[data-testid="recording-expired1"]').getAttribute("class");
if (!expiredClass.includes("expired")) fails.push("timeline expired class");
if ((await p.locator('[data-testid="recording-expired1"]').getAttribute("data-expired")) !== "true") {
  fails.push("data-expired");
}

await p.locator('[data-testid="recording-expired1"]').click();
await p.waitForSelector('[data-testid="audio-expired"]');
await p.waitForSelector('[data-testid="transcript-card"][data-state="ready"]');
const card = await p.locator('[data-testid="transcript-card"]').innerText();
if (!card.includes("已清除的句子")) fails.push("transcript hidden");
if ((await p.locator('[data-testid="audio-expired"]').innerText()) !== "音訊已過期") fails.push("expired copy");
if (await p.locator("audio").count()) fails.push("player shown for expired");
if (!(await p.locator('[data-testid="no-audio-note"]').count())) fails.push("demo note removed");
const visible = await p.locator(".console").innerText();
if (visible.includes("expired1")) fails.push("uuid visible");

await p.locator('[data-testid="recording-late1"]').click();
await p.waitForSelector('[data-testid="audio-expired"]');
const lateCard = await p.locator('[data-testid="transcript-card"]').innerText();
if (!lateCard.includes("晚到的句子")) fails.push("410 hid transcript");
if (await p.locator("audio").count()) fails.push("player shown after 410");
if (await p.locator('[data-testid="no-audio-note"]').count()) fails.push("demo note on live 410");

await p.locator('[data-testid="recording-live1"]').click();
await p.waitForSelector('[data-testid="audio-element"]');
if (await p.locator('[data-testid="audio-expired"]').count()) fails.push("live marked expired");
const controls = await p.locator("audio").getAttribute("controlsList");
if (!controls || !controls.includes("nodownload")) fails.push("playback controls changed");

await b.close();
console.log(fails.length ? "T-011 FAIL: " + fails.join("; ") : "T-011 PASS");
process.exit(fails.length ? 1 : 0);
