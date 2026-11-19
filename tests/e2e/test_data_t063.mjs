// TK-49／T-063：管理頁一鍵刪除。確認字串不對不能送出；完成後顯示筆數。
// 刪除由 mock 執行，不打真實資料庫。
//   BASE=http://127.0.0.1:3100 node tests/e2e/test_data_t063.mjs
import { chromium } from "playwright";

const B = process.env.BASE ?? "http://127.0.0.1:3100";
const SECRET = "11111111-1111-4111-8111-111111111111";
const fails = [];
let remaining = {
  recordings: 2,
  transcriptions: 2,
  segments: 3,
  audio_files: 1,
  channels_deletable: 1,
};
let deleteCalls = 0;

const browser = await chromium.launch({
  executablePath: process.env.CHROME ?? "/usr/bin/google-chrome",
});
const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
await page.route("**/api/admin/whoami", (route) => route.fulfill({ json: { actor: "ops" } }));
await page.route("**/api/admin/test-data", async (route) => {
  if (route.request().method() === "GET") return route.fulfill({ json: remaining });
  const body = route.request().postDataJSON();
  if (body?.confirm !== "DELETE-TEST-DATA") {
    return route.fulfill({
      status: 400,
      contentType: "application/json",
      body: JSON.stringify({
        error: { code: "VALIDATION_ERROR", message: "confirm 必須是 DELETE-TEST-DATA", details: {} },
      }),
    });
  }
  deleteCalls += 1;
  const deleted = { ...remaining };
  remaining = {
    recordings: 0,
    transcriptions: 0,
    segments: 0,
    audio_files: 0,
    channels_deletable: 0,
  };
  return route.fulfill({
    json: {
      ...deleted,
      file_errors: [{ path: `/var/lib/audio/${SECRET}.mp3`, message: "Permission denied" }],
    },
  });
});

await page.goto(B + "/admin/test-data", { waitUntil: "networkidle" });
await page.waitForSelector('[data-testid="test-data-counts"]');
const counts = await page.locator('[data-testid="test-data-counts"]').innerText();
if (!counts.includes("測試錄音：2") || !counts.includes("句子：3")) fails.push("counts " + counts);
if (await page.locator('[data-testid="test-data-open"]').isDisabled()) fails.push("open disabled");

await page.locator('[data-testid="test-data-open"]').click();
await page.waitForSelector('[data-testid="test-data-dialog"]');
if (!(await page.locator('[data-testid="test-data-go"]').isDisabled())) fails.push("go enabled empty");
await page.locator('[data-testid="test-data-phrase"]').fill("delete-test-data");
if (!(await page.locator('[data-testid="test-data-go"]').isDisabled())) fails.push("go enabled wrong case");
if (deleteCalls !== 0) fails.push("deleted before confirm");

await page.locator('[data-testid="test-data-phrase"]').fill("DELETE-TEST-DATA");
if (await page.locator('[data-testid="test-data-go"]').isDisabled()) fails.push("go still disabled");
await page.locator('[data-testid="test-data-go"]').click();
await page.waitForSelector('[data-testid="test-data-result"]');
const result = await page.locator('[data-testid="test-data-result"]').innerText();
if (!result.includes("已刪除測試錄音 2") || !result.includes("逐字稿 2") || !result.includes("句子 3")) {
  fails.push("result " + result);
}
if (!result.includes("Permission denied")) fails.push("file error missing");
if (result.includes(SECRET)) fails.push("uuid visible");
const after = await page.locator('[data-testid="test-data-counts"]').innerText();
if (!after.includes("測試錄音：0") || !after.includes("可刪測試頻道：0")) fails.push("reload " + after);
if (!(await page.locator('[data-testid="test-data-empty"]').innerText()).includes("沒有測試資料")) {
  fails.push("empty hint");
}
if (!(await page.locator('[data-testid="test-data-open"]').isDisabled())) fails.push("open still enabled");
if (deleteCalls !== 1) fails.push("delete calls " + deleteCalls);

await browser.close();
console.log(fails.length ? "T-063 FAIL: " + fails.join("; ") : "T-063 test data purge PASS");
process.exit(fails.length ? 1 : 0);
