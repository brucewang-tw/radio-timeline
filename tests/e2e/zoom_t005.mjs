// TK-28 / T-004（後半：放大後展開）、T-005（拖曳選取區間 → 僅該範圍）、縮放 15 分～24 小時。
// 用法（在 web/ 下）：cp ../tests/e2e/zoom_t005.mjs .t005.mjs && BASE=http://127.0.0.1:3100 node .t005.mjs
import { chromium } from "playwright";
const B = process.env.BASE ?? "http://127.0.0.1:3100";
const now = Date.now();
const iso = (ms) => new Date(Math.floor(ms / 1000) * 1000).toISOString().replace(".000Z", "Z");
const channels = [
  { id: "c1", channel_key: "145mhz", name: "緊急頻道", frequency_mhz: 145, sort_order: 1 },
  { id: "c2", channel_key: "144880", name: "國道1號", frequency_mhz: 144.88, sort_order: 2 },
];
const rec = (id, ch, agoSec) => ({
  id, channel_id: ch, started_at: iso(now - agoSec * 1000),
  ended_at: iso(now - agoSec * 1000 + 20000), duration_ms: 20000,
  audio_present: true, has_transcription: true, preview: "測試" + id,
});
const all = [
  rec("g1", "c1", 3600), rec("g2", "c1", 3570), rec("g3", "c1", 3540),
  rec("s1", "c1", 10800), rec("x1", "c2", 3570), rec("e1", "c2", 14400),
];
const queries = [];
const b = await chromium.launch({ executablePath: process.env.CHROME ?? "/usr/bin/google-chrome" });
const p = await b.newPage({ viewport: { width: 1200, height: 900 } });
await p.route("**/api/channels", (r) => r.fulfill({ json: { items: channels } }));
await p.route("**/api/recordings?**", (r) => {
  const u = new URL(r.request().url());
  const f = Date.parse(u.searchParams.get("from")), t = Date.parse(u.searchParams.get("to"));
  queries.push([u.searchParams.get("from"), u.searchParams.get("to")]);
  const items = all.filter((x) => Date.parse(x.started_at) < t && Date.parse(x.ended_at) > f);
  r.fulfill({ json: { from: iso(f), to: iso(t), items } });
});
await p.route("**/api/recordings/*/transcription", (r) => r.fulfill({ status: 404, json: {} }));
await p.goto(B + "/", { waitUntil: "networkidle" });
await p.waitForSelector('[data-testid="lane"]');
const fails = [];
const spanMs = async () => Number(await p.locator('[data-testid="zoom-span"]').getAttribute("data-span-ms"));
const ids = () => p.locator('[data-testid^="recording-"]').evaluateAll((els) => els.map((e) => e.getAttribute("data-testid").slice(10)).sort());
if ((await spanMs()) !== 6 * 3600000) fails.push("default span " + (await spanMs()));
if (!(await p.locator('[data-testid="group-g1"]').count())) fails.push("group missing at 6h");

// 按鈕縮小到 24 小時上限
for (let i = 0; i < 5; i++) await p.locator('[data-testid="zoom-out"]').click({ force: true });
await p.waitForTimeout(600);
if ((await spanMs()) !== 24 * 3600000) fails.push("max span " + (await spanMs()));
if (!(await p.locator('[data-testid="zoom-out"]').isDisabled())) fails.push("zoom-out not disabled at 24h");
const lastQ = queries[queries.length - 1];
if (Date.parse(lastQ[1]) - Date.parse(lastQ[0]) !== 24 * 3600000) fails.push("24h query " + lastQ);

// 滾輪以群組位置為錨點放大到 15 分鐘 → 群組展開為單筆（T-004 後半）
for (let i = 0; i < 10; i++) {
  const box = await p.locator('[data-testid="group-g1"], [data-testid="recording-g2"]').first().boundingBox();
  await p.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
  await p.mouse.wheel(0, -100);
  await p.waitForTimeout(80);
}
await p.waitForTimeout(600);
if ((await spanMs()) !== 15 * 60000) fails.push("min span " + (await spanMs()));
if (!(await p.locator('[data-testid="zoom-in"]').isDisabled())) fails.push("zoom-in not disabled at 15m");
if (await p.locator('[data-testid="group-g1"]').count()) fails.push("group not expanded at 15m");
const zoomed = await ids();
for (const id of ["g1", "g2", "g3"]) if (!zoomed.includes(id)) fails.push("expanded missing " + id);
await p.screenshot({ path: "/tmp/t004-zoomed.png", fullPage: true });

// 回到 6 小時，拖曳選取只含 s1 的區間（約 3.5h 前～2.5h 前）→ 重新查詢、僅該範圍（T-005）
for (let i = 0; i < 5; i++) await p.locator('[data-testid="zoom-out"]').click();
await p.waitForTimeout(600);
const plot = await p.locator('[data-testid="lane-plot"]').first().boundingBox();
const f0 = Date.parse(queries[queries.length - 1][0]), t0 = Date.parse(queries[queries.length - 1][1]);
const xAt = (ms) => plot.x + ((ms - f0) / (t0 - f0)) * plot.width;
const selFrom = now - 3.5 * 3600000, selTo = now - 2.5 * 3600000;
await p.mouse.move(xAt(selFrom), plot.y + plot.height / 2);
await p.mouse.down();
await p.mouse.move(xAt(selTo), plot.y + plot.height / 2, { steps: 8 });
if (!(await p.locator('[data-testid="drag-selection"]').count())) fails.push("no drag overlay");
await p.mouse.up();
await p.waitForTimeout(700);
const q = queries[queries.length - 1];
const qSpan = Date.parse(q[1]) - Date.parse(q[0]);
if (Math.abs(qSpan - 3600000) > 120000) fails.push("selected span " + qSpan);
const sel = await ids();
if (sel.join() !== "s1") fails.push("range items " + sel);
const label = await p.locator('[data-testid="window-label"]').textContent();
await p.screenshot({ path: process.env.SHOT ?? "/tmp/t005.png", fullPage: true });
await b.close();
console.log(JSON.stringify({ zoomed, selected: sel, lastQuery: q, label, queries: queries.length }));
console.log(fails.length ? "T-004/T-005 FAIL: " + fails.join("; ") : "T-004（放大展開）/T-005（區間）PASS");
process.exit(fails.length ? 1 : 0);
