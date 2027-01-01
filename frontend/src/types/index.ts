export type UserRole = "admin" | "researcher" | "viewer";

export interface AuthUser {
  id: string;
  username: string;
  role: UserRole;
  is_active: boolean;
  permissions: string[];
  created_at: string | null;
}

export interface AuditLogEntry {
  id: string;
  actor_username: string;
  actor_role: string;
  action: string;
  resource: string;
  allowed: boolean;
  status_code: number;
  created_at: string | null;
}

export interface DatasetSummary {
  id: string;
  name: string;
  kind: "exemplar" | "test";
  version: string;
  description: string;
  item_count: number;
}

export interface ExemplarItem {
  id: string;
  dataset_id: string;
  input_text: string;
  expected_label: string;
  metadata: Record<string, unknown>;
  licence: string;
  content_hash: string;
}

export interface ExperimentRunSummary {
  id: string;
  task_type: string;
  status: string;
  provider_identity: string;
  seed: number;
  summary: Record<string, unknown> | null;
  error_code: string | null;
  created_at: string | null;
}

export interface SafeSettings {
  default_provider: string;
  openai_configured: boolean;
  openai_api_key_env_name: string;
  openai_model: string;
  openai_embedding_model: string;
  limits: {
    timeout_seconds: number;
    max_retries: number;
    step_limit: number;
    token_budget: number;
    max_concurrent_runs: number;
  };
  allowed_labels: string[];
}
