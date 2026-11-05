// TK-26 / T-003：多頻道固定泳道依 sort_order（只顯示 API 回傳的啟用頻道）。
// 以 page.route 模擬公開 API，驗前端排序與泳道配置。用法（在 web/ 下）：
// （ESM 由腳本所在目錄解析套件，需複製到 web/ 執行）
// cp ../tests/e2e/lanes_t003.mjs .t003.mjs && BASE=http://127.0.0.1:3100 node .t003.mjs
import { chromium } from "playwright";
const B = process.env.BASE ?? "http://127.0.0.1:3100";
const now = Date.now();
const iso = (ms) => new Date(Math.floor(ms / 1000) * 1000).toISOString().replace(".000Z", "Z");
// 故意亂序回傳，前端必須依 sort_order 排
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
const laneY = await p.locator('[data-testid="lane"] rect.lane-bg').evaluateAll((els) =>
  els.map((e) => +e.getAttribute("y")));
const blockY = {};
for (const id of ["r1", "r2", "r3"]) {
  blockY[id] = +(await p.locator(`[data-testid="recording-${id}"]`).getAttribute("y"));
}
const orphan = await p.locator('[data-testid="recording-rx"]').count();
await b.close();
const fails = [];
if (JSON.stringify(lanes) !== JSON.stringify(["145mhz", "bbb", "ccc"])) fails.push("order " + lanes);
if (!labels[0].includes("緊急頻道")) fails.push("labels " + labels);
if (!(blockY.r1 === laneY[0] + 6 && blockY.r2 === laneY[1] + 6 && blockY.r3 === laneY[2] + 6)) fails.push("block lanes");
if (orphan !== 0) fails.push("orphan rendered");
if (recQuery.split(",").sort().join() !== "c1,c2,c3") fails.push("query " + recQuery);
console.log(JSON.stringify({ lanes, labels, laneY, blockY, orphan, recQuery }));
console.log(fails.length ? "T-003 FAIL: " + fails.join("; ") : "T-003 PASS");
process.exit(fails.length ? 1 : 0);
