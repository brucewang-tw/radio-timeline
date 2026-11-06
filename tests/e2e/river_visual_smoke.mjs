// 視覺 smoke：氣泡可讀（非細線時長區塊）、4 泳道標籤、控制台文案、無發文／Karma。
import { chromium } from "playwright";
const B = process.env.BASE ?? "http://127.0.0.1:3100";
const now = Date.now();
const iso = (ms) => new Date(Math.floor(ms / 1000) * 1000).toISOString().replace(".000Z", "Z");
const channels = [
  { id: "c1", channel_key: "145mhz", name: "緊急頻道", frequency_mhz: 145, sort_order: 1 },
  { id: "c2", channel_key: "144880", name: "國道1號", frequency_mhz: 144.88, sort_order: 2 },
  { id: "c3", channel_key: "144860", name: "國道3號", frequency_mhz: 144.86, sort_order: 3 },
  { id: "c4", channel_key: "144680", name: "小車俱樂部", frequency_mhz: 144.68, sort_order: 4 },
];
const rec = (id, ch, agoMin, preview) => ({
  id, channel_id: ch, started_at: iso(now - agoMin * 60000),
  ended_at: iso(now - agoMin * 60000 + 25000), duration_ms: 25000,
  audio_present: true, has_transcription: true, preview,
});
const items = [
  rec("a", "c1", 30, "北側車道有故障車輛，請減速"),
  rec("b", "c2", 90, "中壢收費站回堵約三公里"),
  rec("c", "c3", 150, "霧雨路滑請小心"),
  rec("d", "c4", 200, "車聚集合點變更通知"),
];
const b = await chromium.launch({ executablePath: process.env.CHROME ?? "/usr/bin/google-chrome" });
const p = await b.newPage({ viewport: { width: 1440, height: 960 } });
await p.route("**/api/channels", (r) => r.fulfill({ json: { items: channels } }));
await p.route("**/api/recordings?**", (r) =>
  r.fulfill({ json: { from: iso(now - 6 * 3600000), to: iso(now), items } }));
await p.route("**/api/recordings/*/transcription", (r) => r.fulfill({ status: 404, json: {} }));
await p.goto(B + "/", { waitUntil: "networkidle" });
await p.waitForSelector('[data-testid="lane"]');
const fails = [];
const title = await p.title();
if (!title.includes("無線電河道")) fails.push("title " + title);
const h1 = await p.locator("h1").textContent();
if (h1 !== "無線電河道") fails.push("h1 " + h1);
const laneNames = await p.locator('[data-testid="lane-label"]').allTextContents();
if (laneNames.length !== 4) fails.push("lanes " + laneNames.length);
if (!laneNames.some((t) => t.includes("緊急頻道"))) fails.push("missing 緊急");
const bubbles = p.locator("[data-bubble].bubble");
const n = await bubbles.count();
if (n < 4) fails.push("bubbles " + n);
for (let i = 0; i < n; i++) {
  const box = await bubbles.nth(i).boundingBox();
  if (!box || box.width < 180) fails.push("thin bubble " + i + " w=" + box?.width);
}
const body = await p.locator("body").innerText();
if (!body.includes("日期")) fails.push("missing 日期 label");
if (!body.includes("最近 6 小時")) fails.push("missing 最近 6 小時");
if (!body.includes("逐字稿")) fails.push("missing 逐字稿");
if (!body.includes("＋ 放大") || !body.includes("－ 縮小")) fails.push("missing zoom");
for (const bad of ["Karma", "有什麼新鮮事", "Plurk!", "發文"]) {
  if (body.includes(bad)) fails.push("forbidden " + bad);
}
await p.screenshot({ path: process.env.SHOT ?? "/tmp/river-smoke.png", fullPage: true });
await b.close();
console.log(JSON.stringify({ title, h1, laneNames, bubbles: n }));
console.log(fails.length ? "RIVER-SMOKE FAIL: " + fails.join("; ") : "RIVER-SMOKE PASS");
process.exit(fails.length ? 1 : 0);
