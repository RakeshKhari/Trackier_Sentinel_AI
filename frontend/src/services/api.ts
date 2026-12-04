import type {
  CampaignHealth,
  CampaignRow,
  Investigation,
  Page,
  PostbackProfile,
  PostbackValidation,
  QAExecution,
  QASuite,
  ReconRun,
  TrafficReport,
  User,
} from "../types";

const TOKEN_KEY = "sentinel.token";
const USER_KEY = "sentinel.user";

export class ApiError extends Error {
  status: number;
  details?: string[];
  constructor(status: number, message: string, details?: string[]) {
    super(message);
    this.status = status;
    this.details = details;
  }
}

function safeGet(key: string): string | null {
  try {
    return window.localStorage.getItem(key);
  } catch {
    return null;
  }
}

function safeSet(key: string, value: string | null) {
  try {
    if (value === null) window.localStorage.removeItem(key);
    else window.localStorage.setItem(key, value);
  } catch {
    /* storage unavailable - session-only auth */
  }
}

let memToken: string | null = safeGet(TOKEN_KEY);
let onUnauthorized: (() => void) | null = null;
const EXPIRED_KEY = "sentinel.expired";

export const session = {
  token: () => memToken,
  user: (): User | null => {
    const raw = safeGet(USER_KEY);
    try {
      return raw ? (JSON.parse(raw) as User) : null;
    } catch {
      return null;
    }
  },
  set(token: string, user: User) {
    memToken = token;
    safeSet(TOKEN_KEY, token);
    safeSet(USER_KEY, JSON.stringify(user));
  },
  clear() {
    memToken = null;
    safeSet(TOKEN_KEY, null);
    safeSet(USER_KEY, null);
  },
  onUnauthorized(cb: () => void) {
    onUnauthorized = cb;
  },
  consumeExpired(): boolean {
    try {
      const v = window.sessionStorage.getItem(EXPIRED_KEY) === "1";
      window.sessionStorage.removeItem(EXPIRED_KEY);
      return v;
    } catch {
      return false;
    }
  },
};

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  if (memToken) headers.set("Authorization", `Bearer ${memToken}`);
  if (init.body && !(init.body instanceof FormData)) headers.set("Content-Type", "application/json");
  let res: Response;
  try {
    res = await fetch(`/api/v1${path}`, { ...init, headers });
  } catch {
    throw new ApiError(0, "Cannot reach the Sentinel API. Is the backend running on port 8000?");
  }
  if (res.status === 401 && !path.startsWith("/auth/login")) {
    const hadSession = !!memToken;
    session.clear();
    if (hadSession) {
      try { window.sessionStorage.setItem(EXPIRED_KEY, "1"); } catch { /* ignore */ }
    }
    onUnauthorized?.();
  }
  if (!res.ok) {
    let message = `Request failed (${res.status})`;
    let details: string[] | undefined;
    try {
      const body = await res.json();
      if (typeof body.detail === "string") message = body.detail;
      else if (body.detail?.message) {
        message = body.detail.message;
        details = body.detail.errors;
      }
      if (body.errors) details = body.errors.map((e: { field: string; message: string }) => `${e.field}: ${e.message}`);
    } catch {
      /* non-JSON error */
    }
    throw new ApiError(res.status, message, details);
  }
  const ct = res.headers.get("content-type") || "";
  return (ct.includes("application/json") ? res.json() : res.text()) as Promise<T>;
}

async function download(path: string, filename: string) {
  const headers = new Headers();
  if (memToken) headers.set("Authorization", `Bearer ${memToken}`);
  const res = await fetch(`/api/v1${path}`, { headers });
  if (!res.ok) throw new ApiError(res.status, "Download failed");
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

async function blobUrl(path: string): Promise<string> {
  const headers = new Headers();
  if (memToken) headers.set("Authorization", `Bearer ${memToken}`);
  const res = await fetch(path, { headers });
  if (!res.ok) throw new ApiError(res.status, "Artifact unavailable");
  return URL.createObjectURL(await res.blob());
}

const qs = (params: Record<string, string | number | undefined | null | boolean>) => {
  const p = new URLSearchParams();
  Object.entries(params).forEach(([k, v]) => {
    if (v !== undefined && v !== null && v !== "") p.set(k, String(v));
  });
  const s = p.toString();
  return s ? `?${s}` : "";
};

export const api = {
  health: () => request<{ status: string; ai_mode: string; claude_model: string | null; version: string }>("/health"),
  login: (email: string, password: string) =>
    request<{ access_token: string; user: User; expires_at: number }>("/auth/login", { method: "POST", body: JSON.stringify({ email, password }) }),
  me: () => request<User>("/auth/me"),
  dataSource: () => request<{ type: "synthetic" | "trackier"; network?: string | null; display: string; last_sync_at?: string | null }>("/data-source"),
  trackierStatus: () => request<any>("/integrations/trackier/status"),
  trackierSync: (days = 7) => request<any>(`/integrations/trackier/sync?days=${days}`, { method: "POST" }),
  aiStatus: () => request<{ mode: string; model: string | null; note: string; effort: string | null }>("/ai/status"),
  overview: () => request<any>("/dashboard/overview"),
  chat: (body: { message: string; campaign_id?: string; publisher_id?: string; click_id?: string; conversation_id?: string }) =>
    request<{ conversation_id: string; intent: any; investigation: Investigation }>("/ai/chat", { method: "POST", body: JSON.stringify(body) }),
  attributionReadOnly: (clickId: string) => request<Investigation>(`/attribution/${encodeURIComponent(clickId)}`),
  suggestions: () => request<{ questions: string[]; example_clicks: { click_id: string; label: string }[] }>("/ai/suggestions"),
  trafficReport: (params: Record<string, string | undefined>) => request<TrafficReport>(`/traffic/report${qs(params)}`),
  investigate: (body: { click_id?: string; transaction_id?: string; campaign_id?: string; publisher_id?: string }) =>
    request<Investigation>("/attribution/investigate", { method: "POST", body: JSON.stringify(body) }),
  searchClicks: (params: Record<string, string | number | undefined>) => request<Page<any>>(`/attribution/clicks${qs(params)}`),
  validatePostback: (url: string, profile_id?: number, explain = true, advertiser_id?: string) =>
    request<{ validation: PostbackValidation; investigation: Investigation | null }>("/postbacks/validate", {
      method: "POST",
      body: JSON.stringify({ url, profile_id, explain, advertiser_id: advertiser_id || undefined }),
    }),
  profiles: () => request<PostbackProfile[]>("/postbacks/profiles"),
  saveProfile: (p: Omit<PostbackProfile, "id" | "is_example" | "updated_at">, id?: number) =>
    request<PostbackProfile>(id ? `/postbacks/profiles/${id}` : "/postbacks/profiles", { method: id ? "PUT" : "POST", body: JSON.stringify(p) }),
  failedPostbacks: () => request<Investigation>("/postbacks/failed"),
  campaigns: (params: Record<string, string | number | undefined> = {}) => request<Page<CampaignRow>>(`/campaigns${qs(params)}`),
  campaignHealth: (id: string) => request<CampaignHealth>(`/campaigns/${encodeURIComponent(id)}/health`),
  investigateCampaign: (id: string) => request<Investigation>(`/campaigns/${encodeURIComponent(id)}/investigate`, { method: "POST" }),
  publishers: () => request<{ publisher_id: string; name: string }[]>("/publishers"),
  advertisers: () => request<any[]>("/advertisers"),
  traffic: (body: { campaign_id?: string; publisher_id?: string; start?: string; end?: string }) =>
    request<{ report: TrafficReport; investigation: Investigation }>("/traffic/analyze", { method: "POST", body: JSON.stringify(body) }),
  runReconciliation: (form: FormData) => request<ReconRun>("/reconciliation/run", { method: "POST", body: form }),
  reconRuns: () => request<Page<any>>("/reconciliation"),
  reconRun: (id: string) => request<ReconRun>(`/reconciliation/${id}`),
  downloadReport: (id: string) => download(`/reconciliation/${id}/report.csv`, `reconciliation_${id.slice(0, 8)}.csv`),
  downloadSample: (kind: "advertiser" | "platform") => download(`/reconciliation/samples/${kind}`, `${kind}_conversions.csv`),
  investigations: (params: Record<string, string | number | undefined>) => request<Page<any>>(`/investigations${qs(params)}`),
  investigation: (id: string) => request<Investigation>(`/investigations/${id}`),
  qaSuites: () => request<QASuite[]>("/qa/suites"),
  qaRun: (suite: string) => request<{ run_id: string }>("/qa/run", { method: "POST", body: JSON.stringify({ suite }) }),
  qaRuns: () => request<Page<QAExecution>>("/qa/executions?page_size=20"),
  qaTests: (runId: string) => request<Page<QAExecution>>(`/qa/executions?run_id=${runId}&page_size=200`),
  artifactUrl: blobUrl,
  settings: () => request<any>("/settings"),
  saveThresholds: (t: Record<string, unknown>) => request<any>("/settings/thresholds", { method: "PUT", body: JSON.stringify(t) }),
  auditLogs: (page = 1) => request<Page<any>>(`/audit-logs?page=${page}&page_size=15`),
};
