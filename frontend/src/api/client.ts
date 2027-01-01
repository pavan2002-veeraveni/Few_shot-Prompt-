import type {
  AuditLogEntry,
  AuthUser,
  DatasetSummary,
  ExemplarItem,
  ExperimentRunSummary,
  SafeSettings,
  UserRole,
} from "../types";

const BASE = "/api";
const TOKEN_KEY = "fewshotlab_access_token";

export function getStoredToken(): string | null {
  try {
    return localStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}

export function setStoredToken(token: string | null): void {
  try {
    if (token) localStorage.setItem(TOKEN_KEY, token);
    else localStorage.removeItem(TOKEN_KEY);
  } catch {
    // Ignore storage errors (e.g., strict private browsing)
  }
}

let onUnauthorized: (() => void) | null = null;
export function setUnauthorizedHandler(fn: (() => void) | null): void {
  onUnauthorized = fn;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const token = getStoredToken();
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...(init?.headers as Record<string, string> | undefined),
  };
  if (token) headers.Authorization = `Bearer ${token}`;

  const res = await fetch(`${BASE}${path}`, { ...init, headers });
  if (res.status === 401 && !path.startsWith("/auth/login")) {
    setStoredToken(null);
    onUnauthorized?.();
  }
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new Error(body?.detail?.message || body?.detail || `HTTP ${res.status}`);
  }
  return res.json() as Promise<T>;
}

export async function fetchAuthenticatedBlobUrl(path: string): Promise<string> {
  const token = getStoredToken();
  const res = await fetch(`${BASE}${path}`, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  });
  if (!res.ok) {
    throw new Error(`Download failed (HTTP ${res.status})`);
  }
  const blob = await res.blob();
  return URL.createObjectURL(blob);
}

export async function downloadAuthenticatedFile(path: string, filename: string): Promise<void> {
  const url = await fetchAuthenticatedBlobUrl(path);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export const api = {
  // Public / Auth
  health: () => request<{ status: string; database: string }>("/health"),
  login: async (username: string, password: string) => {
    const data = await request<{ access_token: string; token_type: string; user: AuthUser }>(
      "/auth/login",
      { method: "POST", body: JSON.stringify({ username, password }) }
    );
    setStoredToken(data.access_token);
    return data.user;
  },
  logout: () => {
    setStoredToken(null);
  },
  me: () => request<AuthUser>("/auth/me"),
  listRoles: () => request<{ roles: Record<string, string[]> }>("/auth/roles"),
  listUsers: () => request<{ users: AuthUser[] }>("/auth/users"),
  createUser: (payload: { username: string; password: string; role: UserRole }) =>
    request<AuthUser>("/auth/users", { method: "POST", body: JSON.stringify(payload) }),
  updateUserRole: (userId: string, payload: { role?: UserRole; is_active?: boolean }) =>
    request<AuthUser>(`/auth/users/${encodeURIComponent(userId)}/role`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),
  listAuditLogs: (limit = 50) =>
    request<{ total: number; logs: AuditLogEntry[] }>(`/auth/audit-logs?limit=${limit}`),

  // Protected Workbench APIs
  getSettings: () => request<SafeSettings>("/settings"),
  listDatasets: () => request<{ datasets: DatasetSummary[] }>("/datasets"),
  checkLeakage: (exId: string, testId: string) =>
    request<{ clean: boolean; overlap_count: number; overlaps: unknown[] }>(
      `/datasets/leakage-check?exemplar_dataset_id=${encodeURIComponent(exId)}&test_dataset_id=${encodeURIComponent(testId)}`
    ),
  listExemplars: (datasetId?: string) =>
    request<{ dataset_id: string; total: number; items: ExemplarItem[] }>(
      datasetId ? `/exemplars?dataset_id=${encodeURIComponent(datasetId)}` : "/exemplars"
    ),
  createExemplar: (payload: { input_text: string; expected_label: string; licence: string }) =>
    request<{ id: string }>("/exemplars", { method: "POST", body: JSON.stringify(payload) }),
  deleteExemplar: (id: string) =>
    request<{ deleted: boolean }>(`/exemplars/${encodeURIComponent(id)}`, { method: "DELETE" }),
  importExemplars: (jsonl: string) =>
    request<{ inserted: number; errors: unknown[] }>("/exemplars/import", {
      method: "POST",
      body: JSON.stringify({ jsonl }),
    }),
  listExperiments: () => request<{ runs: ExperimentRunSummary[] }>("/experiments"),
  createExperiment: (payload: Record<string, unknown>) =>
    request<{ id: string; status: string }>("/experiments", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  getExperiment: (id: string) => request<Record<string, unknown>>(`/experiments/${id}`),
  getExperimentTraces: (id: string) =>
    request<{ total: number; events: Array<Record<string, unknown>> }>(`/experiments/${id}/traces`),
  cancelExperiment: (id: string) =>
    request<{ cancel_requested: boolean }>(`/experiments/${id}/cancel`, { method: "POST" }),
};
