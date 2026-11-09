// 視覺 smoke：氣泡可讀（非細線時長區塊）、4 泳道標籤、控制台文案、無發文／Karma。
// t36u：縮放在上方工具列；氣泡不顯示「已轉錄」；畫面不顯示「已選取錄音 uuid」。
// t35u（2026-11-06）：河道收窄不撐滿、篩選欄在河道上方、DEMO 文字（無音訊）只顯示逐字稿不顯示播放器。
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
  { ...rec("demo1", "c1", 120, "【示範】緊急頻道例行測試"), audio_present: false },
];
const b = await chromium.launch({ executablePath: process.env.CHROME ?? "/usr/bin/google-chrome" });
const p = await b.newPage({ viewport: { width: 1440, height: 960 } });
await p.route("**/api/channels", (r) => r.fulfill({ json: { items: channels } }));
await p.route("**/api/recordings?**", (r) =>
  r.fulfill({ json: { from: iso(now - 6 * 3600000), to: iso(now), items } }));
await p.route("**/api/recordings/*/transcription", (r) => {
  if (r.request().url().includes("/demo1/"))
    return r.fulfill({ json: { recording_id: "demo1", status: "completed", full_text: "【示範】緊急頻道例行測試",
      edited_at: null, segments: [{ id: "s1", sequence: 0, start_ms: 0, end_ms: 25000, text: "【示範】緊急頻道例行測試" }] } });
  return r.fulfill({ status: 404, json: {} });
});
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
  if (box && (box.height < 24 || box.height > 28)) fails.push("bubble height " + i + " h=" + box.height);
}
// 泳道再縮 1/4，約 100px（舊約 134px）；河道區塊不撐滿視窗
const laneHs = await p.locator('[data-testid="lane"]').evaluateAll((els) => els.map((e) => e.getBoundingClientRect().height));
if (laneHs.some((h) => Math.abs(h - 100) > 2)) fails.push("lane height " + laneHs);
const slot = await p.locator("section.river-slot").boundingBox();
const shell = await p.locator('[data-testid="river-shell"]').boundingBox();
if (!slot || slot.height > 960 * 0.85) fails.push("river slot fills screen h=" + slot?.height);
if (!shell || !slot || slot.height - shell.height > 200) fails.push("too much blank in river " + slot?.height + "/" + shell?.height);
// 篩選欄在標題之下、時間軸之上
const h1Box = await p.locator("h1").boundingBox();
const dateBox = await p.locator('[data-testid="filter-date"]').boundingBox();
const plotBox = await p.locator('[data-testid="river-plot"]').boundingBox();
if (!(h1Box && dateBox && plotBox && h1Box.y < dateBox.y && dateBox.y + dateBox.height <= plotBox.y))
  fails.push("filter not above timeline");
if (await p.locator('.console [data-testid="filter-date"]').count()) fails.push("filter still in console");
// t36u：縮放在上方工具列（篩選欄旁），不在底部控制台
const zoomTop = await p.locator('[data-testid="river-filter"] [data-testid="zoom-in"]').count()
  + await p.locator('[data-testid="river-filter"] [data-testid="zoom-out"]').count();
const zoomBox = await p.locator('[data-testid="zoom-in"]').boundingBox();
if (zoomTop !== 2 || !(zoomBox && zoomBox.y + zoomBox.height <= plotBox.y)) fails.push("zoom not in top bar");
if (await p.locator('.console [data-testid="zoom-bar"]').count()) fails.push("zoom still in console");
const bubbleTexts = await p.locator("[data-bubble]").allInnerTexts();
if (bubbleTexts.some((t) => t.includes("已轉錄"))) fails.push("bubble shows 已轉錄");
// DEMO（audio_present=false）：只顯示逐字稿、不顯示播放器
await p.locator('[data-testid="recording-demo1"]').click();
await p.waitForSelector('[data-testid="no-audio-note"]');
await p.waitForSelector('[data-testid="transcript-card"][data-state="ready"]', { timeout: 5000 }).catch(() => {});
if (await p.locator("audio").count()) fails.push("player shown for demo");
if (!(await p.locator('[data-testid="transcript-card"]').innerText()).includes("示範")) fails.push("demo transcript missing");
const body = await p.locator("body").innerText();
if (/已選取錄音/.test(body) || body.includes("demo1")) fails.push("selection uuid visible");
if (!body.includes("日期")) fails.push("missing 日期 label");
if (!body.includes("最近 6 小時")) fails.push("missing 最近 6 小時");
if (!body.includes("逐字稿")) fails.push("missing 逐字稿");
if (!body.includes("＋ 放大") || !body.includes("－ 縮小")) fails.push("missing zoom");
for (const bad of ["Karma", "有什麼新鮮事", "Plurk!", "發文"]) {
  if (body.includes(bad)) fails.push("forbidden " + bad);
}
await p.screenshot({ path: process.env.SHOT ?? "/tmp/river-smoke.png", fullPage: true });
await b.close();
console.log(JSON.stringify({ title, h1, laneNames, bubbles: n, laneHs, slotH: slot?.height, shellH: shell?.height }));
console.log(fails.length ? "RIVER-SMOKE FAIL: " + fails.join("; ") : "RIVER-SMOKE PASS");
process.exit(fails.length ? 1 : 0);
