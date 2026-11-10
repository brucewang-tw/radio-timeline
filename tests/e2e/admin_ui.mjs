// TK-38 管理介面 UI：T-021–T-027、T-030、T-031，以及 T-028 的提示、T-029 的 403 顯示。
// 用法：在 web/ 建置並啟動後
//   BASE=http://127.0.0.1:3100 node ../tests/e2e/admin_ui.mjs
import { chromium } from "playwright";

const B = process.env.BASE ?? "http://127.0.0.1:3100";
const REC = "11111111-1111-4111-8111-111111111111";
const REC2 = "22222222-2222-4222-8222-222222222222";
const RECF = "66666666-6666-4666-8666-666666666666";
const TX = "33333333-3333-4333-8333-333333333333";
const TX2 = "44444444-4444-4444-8444-444444444444";
const TXF = "55555555-5555-4555-8555-555555555555";
const fails = [];

const channels = [
  {
    id: "c-has",
    channel_key: "hasrec",
    name: "有錄音",
    frequency_mhz: 145,
    description: null,
    sort_order: 1,
    is_active: true,
    created_at: "2026-11-04T01:00:00Z",
    updated_at: "2026-11-04T01:00:00Z",
  },
];
let retention = {
  retention_days: 14,
  min: 1,
  max: 365,
  updated_at: "2026-11-04T01:00:00Z",
  updated_by: "system",
};
const segments = [{ id: "seg-0", sequence: 0, start_ms: 0, end_ms: 1000, text: "原句" }];
let fullText = "原句";
let editedAt = null;
const jobs = [
  {
    id: "job-1",
    trigger: "schedule",
    status: "succeeded",
    scan_roots: ["/audio"],
    started_at: "2026-11-04T01:00:00Z",
    finished_at: "2026-11-04T01:00:05Z",
    files_seen: 1,
    files_imported: 1,
    files_skipped: 0,
    files_failed: 0,
    errors: [],
  },
];
let importRunning = false;
const audits = Array.from({ length: 51 }, (_, i) => ({
  id: i + 1,
  occurred_at: `2026-11-04T${String(i % 24).padStart(2, "0")}:00:00Z`,
  actor: "admin",
  action: i % 2 === 0 ? "settings.retention.update" : "channel.create",
  target_type: i % 2 === 0 ? "settings" : "channel",
  target_id: i % 2 === 0 ? "audio_retention_days" : "c-has",
  summary: i % 2 === 0 ? { from: 14, to: 7 } : { before: null, after: { name: "有錄音" } },
  source_ip: null,
}));
let auth = 401;
let retryCalls = 0;

function err(status, message, code) {
  return {
    status,
    contentType: "application/json",
    body: JSON.stringify({ error: { code, message, details: {} } }),
  };
}

const b = await chromium.launch({ executablePath: process.env.CHROME ?? "/usr/bin/google-chrome" });
const p = await b.newPage({ viewport: { width: 1280, height: 800 } });

await p.route("**/api/admin/whoami", (r) => {
  if (auth === 401) return r.fulfill(err(401, "未驗證", "UNAUTHORIZED"));
  if (auth === 403) return r.fulfill(err(403, "拒絕存取", "FORBIDDEN"));
  return r.fulfill({ json: { actor: "ops" } });
});
await p.route("**/api/admin/channels", async (r) => {
  const method = r.request().method();
  if (method === "GET") return r.fulfill({ json: { items: channels } });
  const body = r.request().postDataJSON();
  if (channels.some((ch) => ch.channel_key === String(body.channel_key).toLowerCase())) {
    return r.fulfill(err(409, "channel_key 已存在", "CONFLICT"));
  }
  channels.push({
    id: "c-new",
    channel_key: String(body.channel_key).toLowerCase(),
    name: body.name,
    frequency_mhz: body.frequency_mhz,
    description: body.description,
    sort_order: body.sort_order,
    is_active: body.is_active,
    created_at: "2026-11-04T02:00:00Z",
    updated_at: "2026-11-04T02:00:00Z",
  });
  return r.fulfill({ status: 201, json: channels[channels.length - 1] });
});
await p.route("**/api/admin/channels/*", async (r) => {
  const id = r.request().url().split("/").pop();
  const ch = channels.find((item) => item.id === id);
  if (!ch) return r.fulfill(err(404, "頻道不存在", "NOT_FOUND"));
  if (r.request().method() === "DELETE") {
    if (ch.channel_key === "hasrec") return r.fulfill(err(409, "此頻道已有錄音，請改為停用", "CONFLICT"));
    channels.splice(channels.indexOf(ch), 1);
    return r.fulfill({ status: 204, body: "" });
  }
  const body = r.request().postDataJSON();
  if (body.channel_key && channels.some((item) => item !== ch && item.channel_key === String(body.channel_key).toLowerCase())) {
    return r.fulfill(err(409, "channel_key 已存在", "CONFLICT"));
  }
  Object.assign(ch, body, {
    channel_key: body.channel_key ? String(body.channel_key).toLowerCase() : ch.channel_key,
    updated_at: "2026-11-04T03:00:00Z",
  });
  return r.fulfill({ json: ch });
});
await p.route("**/api/admin/settings/retention", async (r) => {
  if (r.request().method() === "GET") return r.fulfill({ json: retention });
  const days = r.request().postDataJSON().retention_days;
  if (typeof days !== "number" || !Number.isInteger(days) || days < 1 || days > 365) {
    return r.fulfill(err(400, "retention_days 必須介於 1 到 365", "VALIDATION_ERROR"));
  }
  retention = { ...retention, retention_days: days, updated_by: "ops", updated_at: "2026-11-04T04:00:00Z" };
  return r.fulfill({ json: retention });
});
await p.route("**/api/admin/import-jobs**", async (r) => {
  const url = new URL(r.request().url());
  if (r.request().method() === "POST") {
    if (importRunning) return r.fulfill(err(409, "已有進行中的匯入", "CONFLICT"));
    const job = { ...jobs[0], id: "job-manual", trigger: "manual", status: "succeeded", started_at: "2026-11-04T05:00:00Z" };
    jobs.unshift(job);
    return r.fulfill({ status: 202, json: job });
  }
  const page = Number(url.searchParams.get("page") ?? "1");
  const pageSize = Number(url.searchParams.get("page_size") ?? "50");
  const start = (page - 1) * pageSize;
  return r.fulfill({ json: { items: jobs.slice(start, start + pageSize), page, page_size: pageSize, total: jobs.length } });
});
await p.route("**/api/admin/audit-logs**", (r) => {
  const url = new URL(r.request().url());
  const action = url.searchParams.get("action");
  const page = Number(url.searchParams.get("page") ?? "1");
  const pageSize = Number(url.searchParams.get("page_size") ?? "50");
  const filtered = audits.filter((row) => !action || row.action === action);
  const start = (page - 1) * pageSize;
  return r.fulfill({
    json: { items: filtered.slice(start, start + pageSize), page, page_size: pageSize, total: filtered.length },
  });
});
const adminTranscriptions = [
  {
    id: TXF,
    status: "failed",
    retry_count: 3,
    last_error: "引擎失敗",
    updated_at: "2026-11-04T02:00:00Z",
    edited_at: null,
    recording: {
      id: RECF,
      channel_key: "hasrec",
      channel_name: "有錄音",
      started_at: "2026-11-04T02:30:00Z",
      duration_ms: 20000,
    },
  },
  {
    id: TX,
    status: "completed",
    retry_count: 0,
    last_error: null,
    updated_at: "2026-11-04T01:40:00Z",
    edited_at: null,
    recording: {
      id: REC,
      channel_key: "hasrec",
      channel_name: "有錄音",
      started_at: "2026-11-04T01:30:00Z",
      duration_ms: 20000,
    },
  },
  {
    id: TX2,
    status: "processing",
    retry_count: 1,
    last_error: null,
    updated_at: "2026-11-04T02:40:00Z",
    edited_at: null,
    recording: {
      id: REC2,
      channel_key: "hasrec",
      channel_name: "有錄音",
      started_at: "2026-11-04T03:30:00Z",
      duration_ms: 20000,
    },
  },
];
await p.route("**/api/admin/transcriptions/*/retry", async (r) => {
  retryCalls += 1;
  const id = r.request().url().split("/").slice(-2)[0];
  if (id === TX2) return r.fulfill(err(409, "轉錄處理中，不可重試", "CONFLICT"));
  return r.fulfill({ status: 202, json: { id, status: "pending", retry_count: 0 } });
});
await p.route("**/api/admin/transcriptions**", async (r) => {
  const url = new URL(r.request().url());
  if (r.request().method() !== "GET" || url.pathname.includes("/retry")) return r.fallback();
  const status = url.searchParams.get("status");
  const page = Number(url.searchParams.get("page") ?? "1");
  const pageSize = Number(url.searchParams.get("page_size") ?? "50");
  const filtered = adminTranscriptions.filter((row) => !status || row.status === status);
  const start = (page - 1) * pageSize;
  return r.fulfill({
    json: {
      items: filtered.slice(start, start + pageSize),
      page,
      page_size: pageSize,
      total: filtered.length,
    },
  });
});
await p.route("**/api/admin/segments/*", async (r) => {
  const text = r.request().postDataJSON().text;
  if (!String(text).trim()) return r.fulfill(err(400, "text 不可為空", "VALIDATION_ERROR"));
  segments[0].text = text;
  fullText = text;
  editedAt = "2026-11-04T06:00:00Z";
  return r.fulfill({ json: segments[0] });
});
await p.route("**/api/channels", (r) => r.fulfill({
  json: { items: [{ id: "c-has", channel_key: "hasrec", name: "有錄音", frequency_mhz: 145, sort_order: 1 }] },
}));
await p.route("**/api/recordings?**", (r) => r.fulfill({
  json: {
    from: "2026-11-03T16:00:00Z",
    to: "2026-11-04T16:00:00Z",
    items: [
      {
        id: REC,
        channel_id: "c-has",
        started_at: "2026-11-04T01:30:00Z",
        ended_at: "2026-11-04T01:30:20Z",
        duration_ms: 20000,
        audio_present: true,
        has_transcription: true,
        preview: "原句",
        transcription_id: TX,
        transcription_status: "completed",
      },
      {
        id: REC2,
        channel_id: "c-has",
        started_at: "2026-11-04T02:30:00Z",
        ended_at: "2026-11-04T02:30:20Z",
        duration_ms: 20000,
        audio_present: true,
        has_transcription: false,
        preview: null,
        transcription_id: TX2,
        transcription_status: "processing",
      },
    ],
  },
}));
await p.route("**/api/recordings/*/transcription", (r) => r.fulfill({
  json: {
    recording_id: REC,
    status: "completed",
    full_text: fullText,
    edited_at: editedAt,
    segments,
    transcription_id: TX,
  },
}));

await p.goto(B + "/admin", { waitUntil: "networkidle" });
if (!(await p.locator('[data-testid="admin-unauth"]').innerText()).includes("未驗證")) fails.push("T-030 missing 未驗證");
auth = 403;
await p.goto(B + "/admin", { waitUntil: "networkidle" });
if (!(await p.locator('[data-testid="admin-forbidden"]').innerText()).includes("拒絕存取")) fails.push("T-029 UI missing 拒絕存取");
auth = 200;
await p.goto(B + "/admin/channels", { waitUntil: "networkidle" });
const shell = await p.locator('[data-testid="admin-shell"]').boundingBox();
const nav = await p.locator('[data-testid="admin-nav"]').boundingBox();
const main = await p.locator('[data-testid="admin-main"]').boundingBox();
if (!(shell && nav && main && nav.x + nav.width <= main.x + 2 && shell.width >= 960)) fails.push("desktop layout");
if ((await p.locator('[data-testid="admin-actor"]').innerText()) !== "管理者：ops") fails.push("actor");

// T-025 create, duplicate 409, rename
await p.locator('[data-testid="channel-create-key"]').fill("TWR");
await p.locator('[data-testid="channel-create-name"]').fill("塔台");
await p.locator('[data-testid="channel-create-submit"]').click();
await p.waitForSelector('[data-testid="channel-row-twr"]');
await p.locator('[data-testid="channel-create-key"]').fill("twr");
await p.locator('[data-testid="channel-create-name"]').fill("重複");
await p.locator('[data-testid="channel-create-submit"]').click();
if (!(await p.locator('[data-testid="channel-error"]').innerText()).includes("channel_key 已存在")) fails.push("T-025 duplicate");
await p.locator('[data-testid="channel-name-twr"]').fill("塔臺");
await p.locator('[data-testid="channel-save-twr"]').click();
await p.waitForSelector('[data-testid="channel-ok"]');
if ((await p.locator('[data-testid="channel-name-twr"]').inputValue()) !== "塔臺") fails.push("T-025 rename");
// T-026
p.once("dialog", (d) => d.accept());
await p.locator('[data-testid="channel-delete-hasrec"]').click();
if (!(await p.locator('[data-testid="channel-error"]').innerText()).includes("請改為停用")) fails.push("T-026");
if (!(await p.locator('[data-testid="channel-row-hasrec"]').count())) fails.push("T-026 row gone");
p.once("dialog", (d) => d.accept());
await p.locator('[data-testid="channel-delete-twr"]').click();
await p.waitForSelector('[data-testid="channel-ok"]');
if (await p.locator('[data-testid="channel-row-twr"]').count()) fails.push("T-025 delete");

// T-027 / T-028 warning
await p.locator('[data-testid="nav-retention"]').click();
await p.waitForSelector('[data-testid="retention-warning"]');
const warning = await p.locator('[data-testid="retention-warning"]').innerText();
if (!warning.includes("無法救回") || !warning.includes("已")) fails.push("T-028 warning");
for (const bad of ["0", "366", "a"]) {
  await p.locator('[data-testid="retention-days"]').fill(bad);
  await p.locator('[data-testid="retention-save"]').click();
  const msg = await p.locator('[data-testid="retention-error"]').innerText();
  if (!msg.includes("1 到 365")) fails.push("T-027 " + bad + " " + msg);
}
await p.locator('[data-testid="retention-days"]').fill("7");
await p.locator('[data-testid="retention-save"]').click();
try {
  await p.waitForSelector('[data-testid="retention-ok"]', { timeout: 3000 });
} catch {
  fails.push("retention save");
}

// 轉錄列表預設失敗；重試與改句子都用列表回傳的 id
await p.locator('[data-testid="nav-transcriptions"]').click();
await p.waitForSelector('[data-testid="tx-row-0"]');
if ((await p.locator('[data-testid="tx-status"]').inputValue()) !== "failed") fails.push("status default");
const txText = await p.locator('[data-testid="tx-table"]').innerText();
for (const secret of [REC, REC2, RECF, TX, TX2, TXF]) {
  if (txText.includes(secret)) fails.push("uuid visible " + secret);
}
if (!txText.includes("失敗") || !txText.includes("引擎失敗")) fails.push("default failed list " + txText);
if (await p.locator('[data-testid="tx-row-1"]').count()) fails.push("failed filter showed extra rows");

retryCalls = 0;
await p.locator('[data-testid="tx-retry-0"]').click();
await p.waitForSelector('[data-testid="tx-ok"]');
const failedOk = await p.locator('[data-testid="tx-ok"]').innerText();
if (retryCalls !== 1 || !failedOk.includes("pending") || !failedOk.includes("0")) fails.push("T-021 failed " + failedOk);
if (await p.locator('[data-testid="retry-confirm-1"]').count()) fails.push("failed asked double confirm");

await p.locator('[data-testid="tx-status"]').selectOption("completed");
await p.waitForSelector('[data-testid="tx-open-0"]');
await p.locator('[data-testid="tx-open-0"]').click();
await p.locator('[data-testid="segment-text-0"]').fill("");
await p.locator('[data-testid="segment-save-0"]').click();
if (!(await p.locator('[data-testid="tx-error"]').innerText()).includes("不可為空")) fails.push("T-024");
await p.locator('[data-testid="segment-text-0"]').fill("修正後句子");
await p.locator('[data-testid="segment-save-0"]').click();
await p.waitForSelector('[data-testid="tx-ok"]');
if ((await p.locator('[data-testid="tx-full-text"]').innerText()) !== "修正後句子") fails.push("T-023 full_text");
if (!(await p.locator('[data-testid="tx-edited-at"]').innerText()).includes("最後修改")) fails.push("T-023 edited");

retryCalls = 0;
await p.locator('[data-testid="tx-retry-0"]').click();
await p.locator('[data-testid="retry-next"]').click();
if (retryCalls !== 0) fails.push("retried before second confirm");
await p.locator('[data-testid="retry-go"]').click();
await p.waitForSelector('[data-testid="tx-ok"]');
const ok = await p.locator('[data-testid="tx-ok"]').innerText();
if (retryCalls !== 1 || !ok.includes("pending") || !ok.includes("0")) fails.push("T-021 completed " + ok);

await p.locator('[data-testid="tx-status"]').selectOption("processing");
await p.waitForSelector('[data-testid="tx-retry-0"]');
await p.locator('[data-testid="tx-retry-0"]').click();
if (!(await p.locator('[data-testid="tx-error"]').innerText()).includes("不可重試")) fails.push("T-022");

// import
await p.locator('[data-testid="nav-imports"]').click();
await p.locator('[data-testid="import-trigger"]').click();
await p.waitForSelector('[data-testid="import-ok"]');
importRunning = true;
await p.locator('[data-testid="import-trigger"]').click();
if (!(await p.locator('[data-testid="import-error"]').innerText()).includes("進行中")) fails.push("import 409");

// T-031 filter + pagination
await p.locator('[data-testid="nav-audit"]').click();
await p.waitForSelector('[data-testid="audit-row"]');
const allCount = await p.locator('[data-testid="audit-row"]').count();
if (allCount !== 50) fails.push("audit page size " + allCount);
if (!(await p.locator('[data-testid="audit-page"]').innerText()).includes("51")) fails.push("audit total");
await p.locator('[data-testid="audit-next"]').click();
await p.waitForTimeout(300);
if ((await p.locator('[data-testid="audit-row"]').count()) !== 1) fails.push("audit page 2");
await p.locator('[data-testid="audit-action"]').selectOption("settings.retention.update");
await p.locator('[data-testid="audit-apply"]').click();
await p.waitForFunction(() => {
  const rows = [...document.querySelectorAll('[data-testid="audit-row"]')];
  return rows.length > 0 && rows.every((row) => row.textContent.includes("修改保留天數"));
});
const labels = await p.locator('[data-testid="audit-row"]').allInnerTexts();
if (!labels.length || labels.some((line) => line.includes("建立頻道"))) fails.push("T-031 filter " + labels.join("|"));
if (labels.some((line) => !line.includes("修改保留天數"))) fails.push("T-031 missing label");

await b.close();
console.log(fails.length ? "TK-38 FAIL: " + fails.join("; ") : "TK-38 admin UI PASS");
process.exit(fails.length ? 1 : 0);
