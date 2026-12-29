import type { DatasetSummary, ExemplarItem, ExperimentRunSummary, SafeSettings } from "../types";

const BASE = "/api";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    headers: { "Content-Type": "application/json", ...(init?.headers || {}) },
    ...init,
  });
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new Error(body?.detail?.message || body?.detail || `HTTP ${res.status}`);
  }
  return res.json() as Promise<T>;
}

export const api = {
  health: () => request<{ status: string; database: string }>("/health"),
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
