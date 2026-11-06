// TK-28 / T-004（放大後展開）、T-005（Shift＋拖曳選取區間）。無線電河道：滾輪改平移，縮放用按鈕。
// cp ../tests/e2e/zoom_t005.mjs .t005.mjs && BASE=http://127.0.0.1:3100 node .t005.mjs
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
const p = await b.newPage({ viewport: { width: 1400, height: 1000 } });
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
// t36u：縮放按鈕（data-testid 不變）位於上方工具列（標題之下、時間軸之上），不在底部控制台
if ((await p.locator('[data-testid="river-filter"] [data-testid="zoom-bar"]').count()) !== 1) fails.push("zoom-bar not in top bar");
if (await p.locator('.console [data-testid="zoom-in"]').count()) fails.push("zoom-in in console");
const spanMs = async () => Number(await p.locator('[data-testid="zoom-span"]').getAttribute("data-span-ms"));
const ids = () => p.locator('[data-testid^="recording-"]').evaluateAll((els) => els.map((e) => e.getAttribute("data-testid").slice(10)).sort());
const plotBox = async () => p.locator('[data-testid="river-plot"]').boundingBox();
const xAt = (box, f, t, ms) => box.x + ((ms - f) / (t - f)) * box.width;

if ((await spanMs()) !== 6 * 3600000) fails.push("default span " + (await spanMs()));
if (!(await p.locator('[data-testid="group-g1"]').count())) fails.push("group missing at 6h");

// 按鈕縮小到 24 小時上限
for (let i = 0; i < 5; i++) await p.locator('[data-testid="zoom-out"]').click({ force: true });
await p.waitForTimeout(600);
if ((await spanMs()) !== 24 * 3600000) fails.push("max span " + (await spanMs()));
if (!(await p.locator('[data-testid="zoom-out"]').isDisabled())) fails.push("zoom-out not disabled at 24h");
const lastQ = queries[queries.length - 1];
if (Date.parse(lastQ[1]) - Date.parse(lastQ[0]) !== 24 * 3600000) fails.push("24h query " + lastQ);

// 以 Shift＋拖曳把視窗對準群組（約 40 分鐘），再按鈕放大到 15 分 → 展開（T-004 後半）
{
  const box = await plotBox();
  const f = Date.parse(queries[queries.length - 1][0]);
  const t = Date.parse(queries[queries.length - 1][1]);
  const g1 = now - 3600 * 1000;
  // 點在河道下半（刻度上方空白）避免點到氣泡
  const y = box.y + box.height - 20;
  await p.keyboard.down("Shift");
  await p.mouse.move(xAt(box, f, t, g1 - 25 * 60000), y);
  await p.mouse.down();
  await p.mouse.move(xAt(box, f, t, g1 + 15 * 60000), y, { steps: 10 });
  await p.mouse.up();
  await p.keyboard.up("Shift");
  await p.waitForTimeout(700);
}
for (let i = 0; i < 8; i++) {
  if (await p.locator('[data-testid="zoom-in"]').isDisabled()) break;
  await p.locator('[data-testid="zoom-in"]').click({ force: true });
  await p.waitForTimeout(150);
}
await p.waitForTimeout(700);
if ((await spanMs()) !== 15 * 60000) fails.push("min span " + (await spanMs()));
if (!(await p.locator('[data-testid="zoom-in"]').isDisabled())) fails.push("zoom-in not disabled at 15m");
if (await p.locator('[data-testid="group-g1"]').count()) fails.push("group not expanded at 15m");
const zoomed = await ids();
for (const id of ["g1", "g2", "g3"]) if (!zoomed.includes(id)) fails.push("expanded missing " + id);
await p.screenshot({ path: "/tmp/t004-zoomed.png", fullPage: true });

// 回到 6 小時後，Shift＋拖曳選取只含 s1 的區間（T-005）
await p.locator('[data-testid="filter-recent"]').click();
await p.waitForTimeout(700);
{
  const box = await plotBox();
  const f = Date.parse(queries[queries.length - 1][0]);
  const t = Date.parse(queries[queries.length - 1][1]);
  const y = box.y + box.height - 20;
  const selFrom = now - 3.5 * 3600000, selTo = now - 2.5 * 3600000;
  await p.keyboard.down("Shift");
  await p.mouse.move(xAt(box, f, t, selFrom), y);
  await p.mouse.down();
  await p.mouse.move(xAt(box, f, t, selTo), y, { steps: 8 });
  if (!(await p.locator('[data-testid="drag-selection"]').count())) fails.push("no drag overlay");
  await p.mouse.up();
  await p.keyboard.up("Shift");
}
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
