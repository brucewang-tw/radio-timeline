/** 管理 API client（同源 /api/admin，由 Next rewrite 轉到 FastAPI）。 */

export class AdminApiError extends Error {
  status: number;
  code: string;

  constructor(status: number, code: string, message: string) {
    super(message);
    this.name = "AdminApiError";
    this.status = status;
    this.code = code;
  }
}

export type AdminChannel = {
  id: string;
  channel_key: string;
  name: string;
  frequency_mhz: number | null;
  description: string | null;
  sort_order: number;
  is_active: boolean;
  created_at: string;
  updated_at: string;
};

export type CapacityEstimate = {
  sample_sufficient: boolean;
  daily_mb: number;
  estimated_total_mb: number;
  current_audio_bytes: number;
  disk_total_bytes: number | null;
  disk_used_bytes: number | null;
  projected_disk_used_pct: number | null;
  over_threshold: boolean;
};

export type Retention = {
  retention_days: number;
  min: number;
  max: number;
  updated_at: string | null;
  updated_by: string | null;
  capacity_estimate: CapacityEstimate;
};

export type ImportJob = {
  id: string;
  trigger: string;
  status: string;
  scan_roots: string[];
  started_at: string | null;
  finished_at: string | null;
  files_seen: number;
  files_imported: number;
  files_skipped: number;
  files_failed: number;
  errors: { path?: string; reason?: string; message?: string }[];
};

export type ImportJobPage = {
  items: ImportJob[];
  page: number;
  page_size: number;
  total: number;
};

export type AuditItem = {
  id: number;
  occurred_at: string;
  actor: string;
  action: string;
  target_type: string;
  target_id: string | null;
  summary: Record<string, unknown>;
  source_ip: string | null;
};

export type AuditPage = {
  items: AuditItem[];
  page: number;
  page_size: number;
  total: number;
};

export const AUDIT_ACTIONS: { value: string; label: string }[] = [
  { value: "", label: "全部動作" },
  { value: "channel.create", label: "建立頻道" },
  { value: "channel.update", label: "修改頻道" },
  { value: "channel.delete", label: "刪除頻道" },
  { value: "settings.retention.update", label: "修改保留天數" },
  { value: "settings.import_source.update", label: "修改錄音來源" },
  { value: "transcription.edit", label: "修改逐字稿" },
  { value: "transcription.retry", label: "手動重試轉錄" },
  { value: "import.manual_trigger", label: "手動匯入" },
  { value: "recording.audio_purged", label: "清除音訊" },
  { value: "recording.audio_missing", label: "音訊缺檔" },
  { value: "test_data.purge", label: "清除測試資料" },
  { value: "alert.test", label: "測試通知" },
];

async function adminFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, {
    ...init,
    cache: "no-store",
    headers: { Accept: "application/json", ...(init?.headers ?? {}) },
  });
  if (res.status === 204) return undefined as T;
  const text = await res.text();
  const body = text ? (JSON.parse(text) as { error?: { code?: string; message?: string } }) : {};
  if (!res.ok) {
    throw new AdminApiError(
      res.status,
      body.error?.code ?? "",
      body.error?.message ?? `HTTP ${res.status}`,
    );
  }
  return body as T;
}

function jsonInit(method: string, body?: unknown): RequestInit {
  return {
    method,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body ?? {}),
  };
}

export type AlertEvent = {
  id: number;
  alert_key: string;
  level: string;
  message: string;
  first_at: string;
  last_sent_at: string | null;
  resolved_at: string | null;
};

export type AlertPage = {
  items: AlertEvent[];
  page: number;
  page_size: number;
  total: number;
};

export type AlertTestResult = {
  channel: string;
  ok: boolean;
  error?: string;
};

export type TranscriptionMetrics = {
  hours: number;
  completed: number;
  audio_seconds: number;
  processing_seconds: number;
  rtf: number | null;
  backlog: {
    pending: number;
    pending_audio_seconds: number;
    oldest_pending_age_s: number;
  };
  incoming_audio_seconds_per_hour: number;
  keeping_up: boolean | null;
};

export function fetchTranscriptionMetrics(): Promise<TranscriptionMetrics> {
  return adminFetch("/api/admin/metrics/transcription?hours=24");
}

export function fetchOpenAlerts(): Promise<AlertPage> {
  return adminFetch("/api/admin/alerts?status=open&page=1");
}

export function sendAlertTest(): Promise<{ results: AlertTestResult[] }> {
  return adminFetch("/api/admin/alerts/test", { method: "POST" });
}

export function fetchWhoami(): Promise<{ actor: string }> {
  return adminFetch("/api/admin/whoami");
}

export function fetchAdminChannels(): Promise<{ items: AdminChannel[] }> {
  return adminFetch("/api/admin/channels");
}

export function createChannel(body: {
  channel_key: string;
  name: string;
  frequency_mhz: number | null;
  description: string | null;
  sort_order: number;
  is_active: boolean;
}): Promise<AdminChannel> {
  return adminFetch("/api/admin/channels", jsonInit("POST", body));
}

export function updateChannel(
  id: string,
  body: Partial<{
    channel_key: string;
    name: string;
    frequency_mhz: number | null;
    description: string | null;
    sort_order: number;
    is_active: boolean;
  }>,
): Promise<AdminChannel> {
  return adminFetch(`/api/admin/channels/${id}`, jsonInit("PATCH", body));
}

export function deleteChannel(id: string): Promise<void> {
  return adminFetch(`/api/admin/channels/${id}`, { method: "DELETE" });
}

export type ImportRootStatus = {
  path: string;
  exists: boolean;
  readable: boolean;
  last_scan_at: string | null;
  last_job_status: string | null;
  last_job_counts: {
    files_seen: number;
    files_imported: number;
    files_skipped: number;
    files_failed: number;
  } | null;
};

export type ImportSource = {
  import_roots: string[];
  source: "db" | "env";
  allowed_bases: string[];
  import_timezone: string;
  roots: ImportRootStatus[];
};

export function fetchImportSource(): Promise<ImportSource> {
  return adminFetch("/api/admin/settings/import-source");
}

export function saveImportSource(body: {
  import_roots?: string[];
  import_timezone?: string;
}): Promise<ImportSource> {
  return adminFetch("/api/admin/settings/import-source", jsonInit("PUT", body));
}

export type TestDataCounts = {
  recordings: number;
  transcriptions: number;
  segments: number;
  audio_files: number;
  channels_deletable: number;
};

export type TestDataPurge = TestDataCounts & {
  file_errors: { path: string; message: string }[];
};

export function fetchTestData(): Promise<TestDataCounts> {
  return adminFetch("/api/admin/test-data");
}

export function purgeTestData(): Promise<TestDataPurge> {
  return adminFetch(
    "/api/admin/test-data",
    jsonInit("DELETE", { confirm: "DELETE-TEST-DATA" }),
  );
}

export function fetchRetention(): Promise<Retention> {
  return adminFetch("/api/admin/settings/retention");
}

export function saveRetention(retentionDays: number | string): Promise<Retention> {
  return adminFetch(
    "/api/admin/settings/retention",
    jsonInit("PUT", { retention_days: retentionDays }),
  );
}

export function fetchImportJobs(page = 1, pageSize = 50): Promise<ImportJobPage> {
  return adminFetch(`/api/admin/import-jobs?page=${page}&page_size=${pageSize}`);
}

export function triggerImport(): Promise<ImportJob> {
  return adminFetch("/api/admin/import-jobs", { method: "POST" });
}

export function fetchAuditLogs(params: {
  action?: string;
  from?: string;
  to?: string;
  page?: number;
  pageSize?: number;
}): Promise<AuditPage> {
  const q = new URLSearchParams();
  if (params.action) q.set("action", params.action);
  if (params.from) q.set("from", params.from);
  if (params.to) q.set("to", params.to);
  q.set("page", String(params.page ?? 1));
  q.set("page_size", String(params.pageSize ?? 50));
  return adminFetch(`/api/admin/audit-logs?${q.toString()}`);
}

export type AdminTranscription = {
  id: string;
  status: string;
  retry_count: number;
  last_error: string | null;
  updated_at: string | null;
  edited_at: string | null;
  recording: {
    id: string;
    channel_key: string;
    channel_name: string;
    started_at: string;
    duration_ms: number;
  };
};

export type AdminTranscriptionPage = {
  items: AdminTranscription[];
  page: number;
  page_size: number;
  total: number;
};

export function fetchAdminTranscriptions(params: {
  status?: string;
  channelId?: string;
  from?: string;
  to?: string;
  page?: number;
  pageSize?: number;
}): Promise<AdminTranscriptionPage> {
  const q = new URLSearchParams();
  if (params.status) q.set("status", params.status);
  if (params.channelId) q.set("channel_id", params.channelId);
  if (params.from) q.set("from", params.from);
  if (params.to) q.set("to", params.to);
  q.set("page", String(params.page ?? 1));
  q.set("page_size", String(params.pageSize ?? 50));
  return adminFetch(`/api/admin/transcriptions?${q.toString()}`);
}

export function retryTranscription(id: string): Promise<{
  id: string;
  status: string;
  retry_count: number;
}> {
  return adminFetch(`/api/admin/transcriptions/${id}/retry`, { method: "POST" });
}

export function patchSegment(id: string, text: string): Promise<{
  id: string;
  sequence: number;
  start_ms: number;
  end_ms: number;
  text: string;
}> {
  return adminFetch(`/api/admin/segments/${id}`, jsonInit("PATCH", { text }));
}
