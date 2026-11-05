// TK-27 / T-004（前半）：密集通聯合併為群組區塊、顯示數量；點群組列出清單；音訊已過期樣式。
// 「放大後展開」由 TK-28 補驗。用法（在 web/ 下）：
// cp ../tests/e2e/groups_t004.mjs .t004.mjs && BASE=http://127.0.0.1:3100 node .t004.mjs
import { chromium } from "playwright";
const B = process.env.BASE ?? "http://127.0.0.1:3100";
const now = Date.now();
const iso = (ms) => new Date(Math.floor(ms / 1000) * 1000).toISOString().replace(".000Z", "Z");
const channels = [
  { id: "c1", channel_key: "145mhz", name: "緊急頻道", frequency_mhz: 145, sort_order: 1 },
  { id: "c2", channel_key: "144880", name: "國道1號", frequency_mhz: 144.88, sort_order: 2 },
];
const rec = (id, ch, agoSec, extra = {}) => ({
  id, channel_id: ch, started_at: iso(now - agoSec * 1000),
  ended_at: iso(now - agoSec * 1000 + 20000), duration_ms: 20000,
  audio_present: true, has_transcription: true, preview: "測試" + id, ...extra,
});
// c1：g1..g3 間隔 30 秒（6 小時視窗下約 1 像素）→ 合併；s1 隔 2 小時 → 單筆
// c2：同時間的 x1 在別的泳道 → 不得併入 c1 群組；e1 音訊已過期
const items = [
  rec("g1", "c1", 3600), rec("g2", "c1", 3570), rec("g3", "c1", 3540),
  rec("s1", "c1", 10800), rec("x1", "c2", 3570),
  rec("e1", "c2", 14400, { audio_present: false }),
];
const b = await chromium.launch({ executablePath: process.env.CHROME ?? "/usr/bin/google-chrome" });
const p = await b.newPage();
await p.route("**/api/channels", (r) => r.fulfill({ json: { items: channels } }));
await p.route("**/api/recordings?**", (r) =>
  r.fulfill({ json: { from: iso(now - 6 * 3600000), to: iso(now), items } }));
await p.route("**/api/recordings/*/transcription", (r) => r.fulfill({ status: 404, json: {} }));
await p.goto(B + "/", { waitUntil: "networkidle" });
await p.waitForSelector('[data-testid="lane"]');
const fails = [];
const groups = await p.locator('[data-testid^="group-"]:not([data-testid^="group-item"]):not([data-testid="group-list"])')
  .evaluateAll((els) => els.map((e) => [e.getAttribute("data-testid"), e.getAttribute("data-count")]));
if (JSON.stringify(groups) !== JSON.stringify([["group-g1", "3"]])) fails.push("groups " + JSON.stringify(groups));
const countText = await p.locator(".group-count").allTextContents();
if (countText.join() !== "3") fails.push("count text " + countText);
for (const id of ["g1", "g2", "g3"])
  if (await p.locator(`[data-testid="recording-${id}"]`).count()) fails.push("member drawn single " + id);
for (const id of ["s1", "x1", "e1"])
  if (!(await p.locator(`[data-testid="recording-${id}"]`).count())) fails.push("single missing " + id);
const exp = await p.locator('[data-testid="recording-e1"]').getAttribute("class");
if (!exp.includes("expired")) fails.push("expired class " + exp);
if (await p.locator('[data-testid="recording-s1"].expired').count()) fails.push("s1 wrongly expired");
// 點群組 → 列出清單（依時間排序）
if (await p.locator('[data-testid="group-list"]').count()) fails.push("list open before click");
await p.locator('[data-testid="group-g1"]').click();
const listIds = await p.locator('[data-testid^="group-item-"]').evaluateAll((els) =>
  els.map((e) => e.getAttribute("data-testid").slice(11)));
if (listIds.join() !== "g1,g2,g3") fails.push("list " + listIds);
// 清單項目 → 走原本的單筆選取
await p.locator('[data-testid="group-item-g2"]').click();
const sel = await p.locator('[data-testid="selection"]').textContent().catch(() => "");
const pressed = await p.locator('[data-testid="group-item-g2"]').getAttribute("aria-pressed");
if (pressed !== "true") fails.push("select via list " + pressed + " " + sel);
// 單筆區塊點擊仍可選取（未改動既有事件）
await p.locator('[data-testid="recording-s1"]').click();
if ((await p.locator('[data-testid="recording-s1"]').getAttribute("aria-pressed")) !== "true") fails.push("single select");
await p.locator('[data-testid="group-g1"]').click();
if (await p.locator('[data-testid="group-list"]').count()) fails.push("toggle close");
await p.screenshot({ path: process.env.SHOT ?? "/tmp/t004.png", fullPage: true });
await b.close();
console.log(JSON.stringify({ groups, countText, listIds, pressed }));
console.log(fails.length ? "T-004 FAIL: " + fails.join("; ") : "T-004 PASS（前半；放大展開於 TK-28 補驗）");
process.exit(fails.length ? 1 : 0);
