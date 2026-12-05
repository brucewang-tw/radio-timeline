// 透過 Nginx 驗證整段播放（2026-11-05 需求變更）。用法（在 web/ 下）：
// BASE=http://127.0.0.1 REC_ID=<已轉錄 id> node ../tests/e2e/play_through_nginx.mjs
import { chromium } from "playwright";
const B = process.env.BASE ?? "http://127.0.0.1";
const ID = process.env.REC_ID;
if (!ID) { console.error("REC_ID required"); process.exit(2); }
const b = await chromium.launch({
  executablePath: process.env.CHROME ?? "/usr/bin/google-chrome",
  args: ["--autoplay-policy=no-user-gesture-required"],
});
const p = await b.newPage();
const audioReqs = [];
p.on("response", (r) => {
  if (r.url().includes("/audio")) audioReqs.push(r.status());
});
await p.goto(B + "/", { waitUntil: "networkidle" });
await p.locator(`[data-testid="recording-${ID}"]`).click();
await p.waitForSelector('[data-testid="segment-1"]');
await p.waitForSelector('[data-testid="audio-element"]');
const texts = await p
  .locator('[data-testid="transcript-segments"] .seg-text')
  .allInnerTexts();
// 點句子不應改變 currentTime／觸發播放
const beforeClick = await p.evaluate(() => {
  const a = document.querySelector("audio");
  return { t: a.currentTime, paused: a.paused };
});
await p.locator('[data-testid="segment-1"]').click({ force: true });
await p.waitForTimeout(400);
const afterClick = await p.evaluate(() => {
  const a = document.querySelector("audio");
  return { t: a.currentTime, paused: a.paused };
});
// 用播放器從 0 開始整段播
await p.evaluate(async () => {
  const a = document.querySelector("audio");
  a.currentTime = 0;
  await a.play();
});
await p.waitForTimeout(3500);
const mid = await p.evaluate(() => {
  const a = document.querySelector("audio");
  const active = document.querySelector(".segment.active");
  return {
    t: a.currentTime,
    paused: a.paused,
    ended: a.ended,
    activeSeq: active ? active.getAttribute("data-testid") : null,
  };
});
console.log(
  JSON.stringify({ texts, beforeClick, afterClick, mid, audioReqs }, null, 2),
);
await p.screenshot({ path: "/tmp/rt_e2e_play.png" });
await b.close();
const okClick =
  afterClick.paused === true &&
  Math.abs(afterClick.t - beforeClick.t) < 0.05;
const okPlay = mid.t > 2.7 || mid.ended === true;
if (!okClick || !okPlay) {
  console.error("FAIL", { okClick, okPlay });
  process.exit(1);
}
console.log("PASS");
