// TK-46 錄音來源頁：讀狀態、在允許基底內改選、非法路徑顯示錯誤且畫面維持原設定。
// 用法：在 web/ 建置並啟動後
//   BASE=http://127.0.0.1:3100 node tests/e2e/import_source.mjs
import fs from "fs";
import os from "os";
import path from "path";
import { chromium } from "playwright";

const B = process.env.BASE ?? "http://127.0.0.1:3100";
const base = fs.mkdtempSync(path.join(os.tmpdir(), "rt-source-"));
const initial = path.join(base, "initial");
const chosen = path.join(base, "chosen");
const extra = path.join(base, "extra");
const outside = fs.mkdtempSync(path.join(os.tmpdir(), "rt-source-out-"));
fs.mkdirSync(initial);
fs.mkdirSync(chosen);
fs.mkdirSync(extra);
fs.chmodSync(initial, 0o755);
fs.chmodSync(chosen, 0o755);

const fails = [];
let saved = {
  import_roots: [initial],
  source: "env",
  import_timezone: "UTC",
};

function real(target) {
  return fs.realpathSync(target);
}

function underBase(target) {
  const rel = path.relative(real(base), real(target));
  return rel === "" || (!rel.startsWith("..") && !path.isAbsolute(rel));
}

function view() {
  return {
    import_roots: saved.import_roots,
    source: saved.source,
    allowed_bases: [real(base)],
    import_timezone: saved.import_timezone,
    roots: saved.import_roots.map((item) => {
      let exists = false;
      let readable = false;
      try {
        const stat = fs.statSync(item);
        exists = true;
        fs.accessSync(item, fs.constants.R_OK | fs.constants.X_OK);
        readable = stat.isDirectory();
      } catch {
        exists = fs.existsSync(item);
      }
      const known = item === initial;
      return {
        path: item,
        exists,
        readable,
        last_scan_at: known ? "2026-11-11T07:00:00Z" : null,
        last_job_status: known ? "succeeded" : null,
        last_job_counts: known
          ? { files_seen: 10, files_imported: 2, files_skipped: 8, files_failed: 0 }
          : null,
      };
    }),
  };
}

function acceptRoots(roots) {
  if (!Array.isArray(roots) || roots.length === 0) return "import_roots 必須是允許基底下、已存在且可讀的絕對目錄";
  const resolved = [];
  for (const item of roots) {
    if (typeof item !== "string" || !path.isAbsolute(item)) {
      return "import_roots 必須是允許基底下、已存在且可讀的絕對目錄";
    }
    let target;
    try {
      target = real(item);
    } catch {
      return "import_roots 必須是允許基底下、已存在且可讀的絕對目錄";
    }
    let stat;
    try {
      stat = fs.statSync(target);
      fs.accessSync(target, fs.constants.R_OK | fs.constants.X_OK);
    } catch {
      return "import_roots 必須是允許基底下、已存在且可讀的絕對目錄";
    }
    if (!stat.isDirectory() || !underBase(target)) {
      return "import_roots 必須是允許基底下、已存在且可讀的絕對目錄";
    }
    resolved.push(target);
  }
  return resolved;
}

const browser = await chromium.launch({ executablePath: process.env.CHROME ?? "/usr/bin/google-chrome" });
const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
await page.route("**/api/admin/whoami", (route) => route.fulfill({ json: { actor: "ops" } }));
await page.route("**/api/admin/settings/import-source", async (route) => {
  if (route.request().method() === "GET") return route.fulfill({ json: view() });
  const body = route.request().postDataJSON();
  const roots = acceptRoots(body.import_roots);
  const timezone = body.import_timezone;
  if (!Array.isArray(roots) || (timezone !== "UTC" && timezone !== "Asia/Taipei")) {
    const message = Array.isArray(roots)
      ? "import_timezone 必須是 UTC 或 Asia/Taipei"
      : roots;
    return route.fulfill({
      status: 400,
      contentType: "application/json",
      body: JSON.stringify({ error: { code: "VALIDATION_ERROR", message, details: { field: "import_roots" } } }),
    });
  }
  saved = { import_roots: roots, source: "db", import_timezone: timezone };
  return route.fulfill({ json: view() });
});

await page.goto(B + "/admin/import-source", { waitUntil: "networkidle" });
await page.waitForSelector('[data-testid="source-root-0"]');
const origin = await page.locator('[data-testid="source-origin"]').innerText();
if (!origin.includes("環境變數") || !origin.includes("UTC")) fails.push("origin " + origin);
const row = await page.locator('[data-testid="source-root-0"]').innerText();
if (!row.includes(initial) || !row.includes("存在") || !row.includes("可讀")) fails.push("row " + row);
if (!row.includes("成功") || !row.includes("看到 10")) fails.push("counts " + row);
if (!row.includes("15:00")) fails.push("taipei time " + row);
if (/\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b/i.test(row)) {
  fails.push("uuid visible");
}
if (!(await page.locator('[data-testid="source-bases"]').innerText()).includes(real(base))) {
  fails.push("bases");
}

await page.locator('[data-testid="source-path-0"]').fill(chosen);
await page.locator('[data-testid="source-timezone"]').selectOption("Asia/Taipei");
await page.locator('[data-testid="source-save"]').click();
await page.waitForSelector('[data-testid="source-ok"]');
const ok = await page.locator('[data-testid="source-ok"]').innerText();
if (!ok.includes("沒有開始掃描") || !ok.includes("前往手動觸發匯入")) fails.push("ok " + ok);
const link = await page.locator('[data-testid="source-go-import"]').getAttribute("href");
if (link !== "/admin/imports") fails.push("link " + link);
const after = await page.locator('[data-testid="source-origin"]').innerText();
if (!after.includes("資料庫") || !after.includes("Asia/Taipei")) fails.push("after " + after);
const chosenRow = await page.locator('[data-testid="source-root-0"]').innerText();
if (!chosenRow.includes(real(chosen))) fails.push("chosen " + chosenRow);

await page.locator('[data-testid="source-add-path"]').click();
await page.locator('[data-testid="source-path-1"]').fill(extra);
await page.locator('[data-testid="source-save"]').click();
await page.waitForSelector('[data-testid="source-root-1"]');
const second = await page.locator('[data-testid="source-root-1"]').innerText();
if (!second.includes(real(extra)) || !second.includes("可讀")) fails.push("second " + second);

await page.locator('[data-testid="source-path-0"]').fill(outside);
await page.locator('[data-testid="source-save"]').click();
await page.waitForSelector('[data-testid="source-error"]');
const err = await page.locator('[data-testid="source-error"]').innerText();
if (!err.includes("越權") || !err.includes("不存在") || !err.includes("不可讀")) fails.push("error " + err);
const kept = await page.locator('[data-testid="source-root-0"]').innerText();
if (!kept.includes(real(chosen)) || kept.includes(outside)) fails.push("changed after error " + kept);
if (!(await page.locator('[data-testid="source-origin"]').innerText()).includes("Asia/Taipei")) {
  fails.push("timezone changed");
}

await browser.close();
fs.rmSync(base, { recursive: true, force: true });
fs.rmSync(outside, { recursive: true, force: true });
console.log(fails.length ? "TK-46 FAIL: " + fails.join("; ") : "TK-46 import source PASS");
process.exit(fails.length ? 1 : 0);
