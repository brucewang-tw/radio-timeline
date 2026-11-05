/** 型別化公開 API client（同源 /api，經 Next rewrites 代理到 FastAPI）。 */

export type Channel = {
  id: string;
  channel_key: string;
  name: string;
  frequency_mhz: number | null;
  sort_order: number;
};

export type Recording = {
  id: string;
  channel_id: string;
  started_at: string;
  ended_at: string;
  duration_ms: number;
  audio_present: boolean;
  has_transcription: boolean;
  preview: string | null;
};

export type RecordingsResponse = {
  from: string;
  to: string;
  items: Recording[];
};

export type Segment = {
  id: string;
  sequence: number;
  start_ms: number;
  end_ms: number;
  text: string;
};

export type Transcription = {
  recording_id: string;
  status: string;
  full_text: string | null;
  edited_at: string | null;
  segments: Segment[];
};

async function getJson<T>(path: string): Promise<T> {
  const res = await fetch(path, {
    headers: { Accept: "application/json" },
    cache: "no-store",
  });
  if (!res.ok) {
    throw new Error(`API ${path} → ${res.status}`);
  }
  return res.json() as Promise<T>;
}

export async function fetchChannels(): Promise<Channel[]> {
  const data = await getJson<{ items: Channel[] }>("/api/channels");
  return data.items;
}

export async function fetchRecordings(params?: {
  from?: string;
  to?: string;
  channelIds?: string[];
}): Promise<RecordingsResponse> {
  const q = new URLSearchParams();
  if (params?.from) q.set("from", params.from);
  if (params?.to) q.set("to", params.to);
  if (params?.channelIds?.length) {
    q.set("channel_ids", params.channelIds.join(","));
  }
  const qs = q.toString();
  return getJson<RecordingsResponse>(`/api/recordings${qs ? `?${qs}` : ""}`);
}

export async function fetchTranscription(
  recordingId: string,
): Promise<Transcription> {
  return getJson<Transcription>(`/api/recordings/${recordingId}/transcription`);
}

/** 音訊串流 URL（相對路徑，交 HTML5 Audio／Range 使用）。 */
export function audioUrl(recordingId: string): string {
  return `/api/recordings/${recordingId}/audio`;
}
