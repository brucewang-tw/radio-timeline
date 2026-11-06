// TK-29 / T-005（日期 → 僅該日範圍）、T-006（頻道篩選 → 僅選取頻道）、T-007（無搜尋）。
// 用法（在 web/ 下）：cp ../tests/e2e/filter_t006.mjs .t006.mjs && BASE=http://127.0.0.1:3100 node .t006.mjs
import { chromium } from "playwright";
const B = process.env.BASE ?? "http://127.0.0.1:3100";
const iso = (ms) => new Date(Math.floor(ms / 1000) * 1000).toISOString().replace(".000Z", "Z");
const now = Date.now();
const channels = [
  { id: "c1", channel_key: "145mhz", name: "緊急頻道", frequency_mhz: 145, sort_order: 1 },
  { id: "c2", channel_key: "144880", name: "國道1號", frequency_mhz: 144.88, sort_order: 2 },
  { id: "c3", channel_key: "144860", name: "國道3號", frequency_mhz: 144.86, sort_order: 3 },
];
const rec = (id, ch, ms) => ({ id, channel_id: ch, started_at: iso(ms), ended_at: iso(ms + 20000),
  duration_ms: 20000, audio_present: true, has_transcription: true, preview: "測試" + id });
const day = Date.parse("2026-10-01T00:00:00+08:00");
const all = [
  rec("r1", "c1", now - 3600e3), rec("r2", "c2", now - 7200e3), rec("r3", "c3", now - 1800e3),
  rec("d1", "c1", day + 10 * 3600e3), rec("d2", "c2", day + 12 * 3600e3),
  rec("o1", "c1", day - 3600e3), rec("o2", "c1", day + 25 * 3600e3),
];
const queries = [];
const b = await chromium.launch({ executablePath: process.env.CHROME ?? "/usr/bin/google-chrome" });
const p = await b.newPage({ viewport: { width: 1200, height: 900 } });
await p.route("**/api/channels", (r) => r.fulfill({ json: { items: channels } }));
await p.route("**/api/recordings?**", (r) => {
  const u = new URL(r.request().url());
  const f = Date.parse(u.searchParams.get("from")), t = Date.parse(u.searchParams.get("to"));
  const ids = (u.searchParams.get("channel_ids") ?? "").split(",").filter(Boolean);
  queries.push({ from: u.searchParams.get("from"), to: u.searchParams.get("to"), ids });
  const items = all.filter((x) => Date.parse(x.started_at) < t && Date.parse(x.ended_at) > f && (!ids.length || ids.includes(x.channel_id)));
  r.fulfill({ json: { from: iso(f), to: iso(t), items } });
});
await p.route("**/api/recordings/*/transcription", (r) => r.fulfill({ status: 404, json: {} }));
await p.goto(B + "/", { waitUntil: "networkidle" });
await p.waitForSelector('[data-testid="lane"]');
const fails = [];
const ids = () => p.locator('[data-testid^="recording-"], [data-testid^="group-"]').evaluateAll((els) => els.map((e) => e.getAttribute("data-testid").replace(/^(recording|group)-/, "")).sort());
const lanes = () => p.locator('[data-testid="lane"]').count();
const last = () => queries[queries.length - 1];
// t35u：篩選欄在河道上方（標題之下、時間軸之上），不在底部控制台
{
  const inTop = await p.locator('[data-testid="river-filter"] [data-testid="filter-date"]').count();
  const d = await p.locator('[data-testid="filter-date"]').boundingBox();
  const pl = await p.locator('[data-testid="river-plot"]').boundingBox();
  if (!inTop || !(d && pl && d.y + d.height <= pl.y)) fails.push("filter not above timeline");
  if (await p.locator('.console [data-testid="filter-date"]').count()) fails.push("filter in console");
}
const today = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Taipei" }).format(new Date());
if ((await p.locator('[data-testid="filter-date"]').inputValue()) !== today) fails.push("date default not today");
if ((await ids()).join() !== "r1,r2,r3") fails.push("default items " + (await ids()));

// T-006 取消 144880、144860 → 只剩緊急頻道
await p.locator('[data-testid="filter-channel-144880"]').uncheck();
await p.locator('[data-testid="filter-channel-144860"]').uncheck();
await p.waitForTimeout(700);
if (last().ids.join() !== "c1") fails.push("channel_ids " + last().ids);
if ((await lanes()) !== 1) fails.push("lanes " + (await lanes()));
if ((await ids()).join() !== "r1") fails.push("ch items " + (await ids()));
await p.screenshot({ path: "/tmp/t006.png", fullPage: true });
// 全取消 → 提示、不查詢
const n0 = queries.length;
await p.locator('[data-testid="filter-channel-145mhz"]').uncheck();
await p.waitForTimeout(700);
if (!(await p.locator('[data-testid="no-channel"]').count())) fails.push("no-channel hint missing");
if (queries.length !== n0) fails.push("queried with no channels");
await p.locator('[data-testid="filter-all"]').click();
await p.waitForTimeout(700);
if ((await lanes()) !== 3) fails.push("all lanes " + (await lanes()));

// T-005 日期 2026-10-01 → 台北當日 00:00～24:00
await p.locator('[data-testid="filter-date"]').fill("2026-10-01");
await p.waitForTimeout(800);
if (last().from !== "2026-09-30T16:00:00Z" || last().to !== "2026-10-01T16:00:00Z") fails.push("date query " + JSON.stringify(last()));
if ((await ids()).join() !== "d1,d2") fails.push("date items " + (await ids()));
const label = await p.locator('[data-testid="window-label"]').textContent();
await p.screenshot({ path: "/tmp/t005-date.png", fullPage: true });
// 「最近 6 小時」快捷
await p.locator('[data-testid="filter-recent"]').click();
await p.waitForTimeout(700);
const span = Date.parse(last().to) - Date.parse(last().from);
if (span !== 6 * 3600e3 || Math.abs(Date.parse(last().to) - Date.now()) > 60e3) fails.push("recent query " + JSON.stringify(last()));
if ((await ids()).join() !== "r1,r2,r3") fails.push("recent items " + (await ids()));

// T-007 頁面不存在搜尋
const search = await p.locator('input[type="search"], [role="search"], input[placeholder*="搜尋"], [data-testid*="search"]').count();
const text = await p.locator("body").innerText();
if (search || text.includes("搜尋")) fails.push("search present");
await b.close();
console.log(JSON.stringify({ label, queries: queries.length, lastQuery: last() }));
console.log(fails.length ? "T-005/T-006/T-007 FAIL: " + fails.join("; ") : "T-005（日期）/T-006（頻道）/T-007（無搜尋）PASS");
process.exit(fails.length ? 1 : 0);
