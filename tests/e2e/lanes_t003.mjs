// TK-26 / T-003：多頻道固定泳道依 sort_order（無線電河道 UI）。
// cp ../tests/e2e/lanes_t003.mjs .t003.mjs && BASE=http://127.0.0.1:3100 node .t003.mjs
import { chromium } from "playwright";
const B = process.env.BASE ?? "http://127.0.0.1:3100";
const now = Date.now();
const iso = (ms) => new Date(Math.floor(ms / 1000) * 1000).toISOString().replace(".000Z", "Z");
const channels = [
  { id: "c3", channel_key: "ccc", name: "第三道", frequency_mhz: 433.5, sort_order: 3 },
  { id: "c1", channel_key: "145mhz", name: "緊急頻道", frequency_mhz: 145, sort_order: 1 },
  { id: "c2", channel_key: "bbb", name: "第二道", frequency_mhz: 146.5, sort_order: 2 },
];
const rec = (id, ch, agoMin) => ({
  id, channel_id: ch, started_at: iso(now - agoMin * 60000),
  ended_at: iso(now - agoMin * 60000 + 30000), duration_ms: 30000,
  audio_present: true, has_transcription: false, preview: null,
});
const items = [rec("r1", "c1", 60), rec("r2", "c2", 120), rec("r3", "c3", 30), rec("rx", "cX", 10)];
let recQuery = "";
const b = await chromium.launch({ executablePath: process.env.CHROME ?? "/usr/bin/google-chrome" });
const p = await b.newPage();
await p.route("**/api/channels", (r) => r.fulfill({ json: { items: channels } }));
await p.route("**/api/recordings?**", (r) => {
  recQuery = new URL(r.request().url()).searchParams.get("channel_ids");
  r.fulfill({ json: { from: iso(now - 6 * 3600000), to: iso(now), items } });
});
await p.goto(B + "/", { waitUntil: "networkidle" });
await p.waitForSelector('[data-testid="lane"]');
const lanes = await p.locator('[data-testid="lane"]').evaluateAll((els) =>
  els.map((e) => e.getAttribute("data-channel-key")));
const labels = await p.locator('[data-testid="lane-label"]').allTextContents();
const laneOf = async (id) =>
  p.locator(`[data-testid="recording-${id}"]`).evaluate((el) =>
    el.closest('[data-testid="lane-plot"]')?.getAttribute("data-channel-key") ?? null);
const blockLane = {
  r1: await laneOf("r1"),
  r2: await laneOf("r2"),
  r3: await laneOf("r3"),
};
const orphan = await p.locator('[data-testid="recording-rx"]').count();
const laneHs = await p.locator('[data-testid="lane"]').evaluateAll((els) => els.map((e) => e.getBoundingClientRect().height));
const bubbleH = await p.locator('[data-testid="recording-r1"]').evaluate((el) => el.getBoundingClientRect().height);
const bubbleW = await p.locator('[data-testid="recording-r1"]').evaluate((el) => el.getBoundingClientRect().width);
await b.close();
const fails = [];
if (JSON.stringify(lanes) !== JSON.stringify(["145mhz", "bbb", "ccc"])) fails.push("order " + lanes);
if (!labels[0].includes("緊急頻道")) fails.push("labels " + labels);
if (!(blockLane.r1 === "145mhz" && blockLane.r2 === "bbb" && blockLane.r3 === "ccc")) fails.push("block lanes " + JSON.stringify(blockLane));
if (orphan !== 0) fails.push("orphan rendered");
if (recQuery.split(",").sort().join() !== "c1,c2,c3") fails.push("query " + recQuery);
if (!(bubbleW >= 200)) fails.push("bubble too narrow " + bubbleW);
// 泳道再縮 1/4：3×32 + 上下各 2 = 100px（舊 134）；氣泡 26px，仍小於軌道
if (laneHs.some((h) => Math.abs(h - 100) > 2)) fails.push("lane height " + laneHs);
if (!(bubbleH >= 24 && bubbleH <= 28)) fails.push("bubble height " + bubbleH);
console.log(JSON.stringify({ lanes, labels, blockLane, orphan, recQuery, bubbleW, bubbleH, laneHs }));
console.log(fails.length ? "T-003 FAIL: " + fails.join("; ") : "T-003 PASS");
process.exit(fails.length ? 1 : 0);
