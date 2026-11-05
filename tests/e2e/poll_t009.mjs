// TK-30 / T-009：轉錄完成 → 下次輪詢自動出現；保留選取／篩選；失敗顯示「更新失敗」。
// 用法（在 web/ 下）：cp ../tests/e2e/poll_t009.mjs .t009.mjs && BASE=http://127.0.0.1:3100 node .t009.mjs
import { chromium } from "playwright";
const B = process.env.BASE ?? "http://127.0.0.1:3100";
const POLL_MS = 1500;
const iso = (ms) => new Date(Math.floor(ms / 1000) * 1000).toISOString().replace(".000Z", "Z");
const now = Date.now();
const channels = [
  { id: "c1", channel_key: "145mhz", name: "緊急頻道", frequency_mhz: 145, sort_order: 1 },
  { id: "c2", channel_key: "144880", name: "國道1號", frequency_mhz: 144.88, sort_order: 2 },
];
const pending = {
  id: "rp", channel_id: "c1", started_at: iso(now - 3600e3), ended_at: iso(now - 3600e3 + 20000),
  duration_ms: 20000, audio_present: true, has_transcription: false, preview: null,
};
const done = { ...pending, has_transcription: true, preview: "塔臺呼叫" };
const other = {
  id: "ro", channel_id: "c2", started_at: iso(now - 1800e3), ended_at: iso(now - 1800e3 + 15000),
  duration_ms: 15000, audio_present: true, has_transcription: true, preview: "其他",
};
let phase = "pending"; // pending → done → fail → done2
const queries = [];
const b = await chromium.launch({ executablePath: process.env.CHROME ?? "/usr/bin/google-chrome" });
const p = await b.newPage({ viewport: { width: 1200, height: 900 } });
await p.addInitScript((ms) => { window.__RADIO_POLL_MS__ = ms; }, POLL_MS);
await p.route("**/api/channels", (r) => r.fulfill({ json: { items: channels } }));
await p.route("**/api/recordings?**", async (r) => {
  const u = new URL(r.request().url());
  queries.push({
    from: u.searchParams.get("from"),
    to: u.searchParams.get("to"),
    ids: (u.searchParams.get("channel_ids") ?? "").split(",").filter(Boolean),
    phase,
  });
  if (phase === "fail") {
    await r.fulfill({ status: 500, body: "boom" });
    return;
  }
  const items = phase === "pending" ? [pending, other] : [done, other];
  await r.fulfill({
    json: { from: u.searchParams.get("from"), to: u.searchParams.get("to"), items },
  });
});
await p.route("**/api/recordings/*/transcription", async (r) => {
  if (r.request().url().includes("/rp/")) {
    await r.fulfill({
      json: {
        recording_id: "rp", status: "completed", full_text: "塔臺呼叫", edited_at: null,
        segments: [{ id: "s0", sequence: 0, start_ms: 0, end_ms: 1000, text: "塔臺呼叫" }],
      },
    });
    return;
  }
  await r.fulfill({ status: 404, json: {} });
});

await p.goto(B + "/", { waitUntil: "networkidle" });
await p.waitForSelector('[data-testid="lane"]');
const fails = [];

// 初次：pending 錄音可見、無逐字稿
if (!(await p.locator('[data-testid="recording-rp"]').count())) fails.push("pending block missing");
await p.locator('[data-testid="recording-rp"]').click();
await p.waitForSelector('[data-testid="transcript-pending"]');
const selBefore = await p.locator('[data-testid="selection"]').textContent();
const updated0 = await p.locator('[data-testid="last-updated"]').textContent();
if (!updated0?.includes("上次更新")) fails.push("last-updated missing: " + updated0);

// 取消 c2 頻道 → 篩選狀態，之後輪詢應保留 channel_ids=c1
await p.locator('[data-testid="filter-channel-144880"]').uncheck();
await p.waitForTimeout(700);
const afterFilter = queries[queries.length - 1];
if (afterFilter.ids.join() !== "c1") fails.push("filter ids " + afterFilter.ids);

// 切到「轉錄完成」，等下次輪詢
phase = "done";
const nBefore = queries.length;
await p.waitForFunction(
  (n) => document.querySelector('[data-testid="last-updated"]') && true,
  nBefore,
  { timeout: 100 },
).catch(() => {});
await p.waitForTimeout(POLL_MS + 1200);
const afterPoll = queries.slice(nBefore);
if (!afterPoll.length) fails.push("no poll after done");
if (afterPoll.some((q) => q.ids.join() !== "c1")) fails.push("poll lost filter " + JSON.stringify(afterPoll));
// 選取應保留；逐字稿應出現
const selAfter = await p.locator('[data-testid="selection"]').textContent();
if (selAfter !== selBefore) fails.push(`selection changed "${selBefore}" → "${selAfter}"`);
await p.waitForSelector('[data-testid="transcript-segments"]', { timeout: 5000 }).catch(() => null);
if (!(await p.locator('[data-testid="transcript-segments"]').count())) {
  fails.push("transcript not auto-shown after poll");
}
const updated1 = await p.locator('[data-testid="last-updated"]').textContent();
if (updated1 === updated0) fails.push("last-updated not refreshed");

// 失敗輪詢 → 「更新失敗」，資料仍在
phase = "fail";
const nFail = queries.length;
await p.waitForTimeout(POLL_MS + 1200);
if (!(await p.locator('[data-testid="poll-error"]').count())) fails.push("poll-error missing");
const errText = await p.locator('[data-testid="poll-error"]').textContent();
if (errText !== "更新失敗") fails.push("poll-error text " + errText);
if (!(await p.locator('[data-testid="recording-rp"]').count())) fails.push("data cleared on fail");
if ((await p.locator('[data-testid="selection"]').textContent()) !== selBefore) fails.push("selection lost on fail");

// 下次再試成功 → 錯誤消失
phase = "done";
await p.waitForTimeout(POLL_MS + 1200);
if (await p.locator('[data-testid="poll-error"]').count()) fails.push("poll-error stuck");
if (queries.length <= nFail) fails.push("no retry after fail");

await p.screenshot({ path: "/tmp/t009-poll.png", fullPage: true });
await b.close();
console.log(JSON.stringify({ queries: queries.length, phases: queries.map((q) => q.phase), updated0, updated1 }));
console.log(fails.length ? "T-009 FAIL: " + fails.join("; ") : "T-009 PASS");
process.exit(fails.length ? 1 : 0);
