# REST API Reference

Base URL:
- Direct backend: `http://localhost:8000` (or configured `BACKEND_PORT`)
- Through Nginx proxy: `http://localhost:5173/api/*` (or configured `FRONTEND_PORT`)
- Interactive OpenAPI/Swagger UI: `GET /docs`

All error responses return JSON with a `detail` object containing `code` and `message` (or Pydantic `422` validation errors).

## Health & Settings

### `GET /api/health`
Executes `SELECT 1` against the configured database.
- **200 OK:** `{"status": "ok", "database": "connected"}`

### `GET /api/settings`
Returns safe non-secret runtime settings.
- **200 OK:**
```json
{
  "default_provider": "mock",
  "openai_configured": false,
  "openai_api_key_env_name": "OPENAI_API_KEY",
  "openai_model": "gpt-4o-mini",
  "openai_embedding_model": "text-embedding-3-small",
  "limits": {
    "timeout_seconds": 15.0,
    "max_retries": 3,
    "step_limit": 300,
    "token_budget": 120000,
    "max_concurrent_runs": 2
  },
  "allowed_labels": ["billing", "technical", "account", "shipping"]
}
```

## Exemplars (`/api/exemplars`)

### `GET /api/exemplars`
Lists curated exemplars for a dataset (defaults to first `kind="exemplar"` dataset).
- **Query params:** `dataset_id` (optional), `limit` (`1–200`, default `50`), `offset` (`>=0`, default `0`).
- **200 OK:** `{ "dataset_id": "...", "total": 24, "items": [...] }`

### `POST /api/exemplars`
Adds a new exemplar with label validation and normalized-hash deduplication.
- **Query params:** `dataset_id` (optional)
- **Body (`ExemplarCreate`):**
```json
{
  "input_text": "My card was charged twice for invoice #402.",
  "expected_label": "billing",
  "metadata": {},
  "licence": "CC0-1.0"
}
```
- **201 Created:** `{ "id": "...", "dataset_id": "...", "content_hash": "..." }`
- **409 Conflict:** `DUPLICATE_EXEMPLAR`

### `PATCH /api/exemplars/{item_id}`
Updates fields on an existing exemplar (`input_text`, `expected_label`, `metadata`, `licence`). Recomputes `content_hash` when `input_text` changes.
- **200 OK:** `{ "id": "...", "updated": true }`
- **404 Not Found:** `NOT_FOUND`
- **422 Unprocessable Entity:** `INVALID_LABEL`

### `DELETE /api/exemplars/{item_id}`
Deletes an exemplar by ID.
- **200 OK:** `{ "deleted": true, "id": "..." }`
- **404 Not Found:** `NOT_FOUND`

### `POST /api/exemplars/import`
Bulk imports JSONL lines (`{"input": "...", "output": "...", "licence": "CC0-1.0", "metadata": {}}`). Skips invalid or duplicate lines and reports line numbers in `errors`.
- **Body:** `{ "jsonl": "<line1>\n<line2>" }`
- **200 OK:** `{ "dataset_id": "...", "inserted": 10, "errors": [] }`
- **400 Bad Request:** `EMPTY_IMPORT`

### `GET /api/exemplars/export`
Exports the exemplar dataset as `text/plain` newline-delimited JSON (`JSONL`).
- **Query params:** `dataset_id` (optional)
- **200 OK:** One JSON object per line, trailing newline if non-empty.

## Datasets (`/api/datasets`)

### `GET /api/datasets`
Lists all datasets with item counts.
- **200 OK:** `{ "datasets": [{ "id", "name", "kind", "version", "description", "item_count" }] }`

### `POST /api/datasets`
Creates a new versioned dataset.
- **Body (`DatasetCreate`):** `{ "name": "my-bank", "kind": "exemplar" | "test", "version": "v1", "description": "" }`
- **201 Created:** `{ "id", "name", "kind", "version" }`
- **409 Conflict:** `DATASET_EXISTS`

### `GET /api/datasets/leakage-check`
Runs Task 5 exact and normalized-hash overlap audit between two datasets.
- **Query params:** `exemplar_dataset_id` (required), `test_dataset_id` (required).
- **200 OK:**
```json
{
  "clean": true,
  "exemplar_count": 24,
  "test_count": 50,
  "overlap_count": 0,
  "overlaps": []
}
```

## Experiments (`/api/experiments`)

### `GET /api/experiments`
Lists recent experiment runs ordered by `created_at DESC`.
- **Query params:** `limit` (`1–100`, default `25`).
- **200 OK:** `{ "runs": [...] }`

### `POST /api/experiments`
Queues an asynchronous experiment run executed by `ExperimentWorker`.
- **Body (`ExperimentCreate`):**
```json
{
  "task_type": "static_vs_dynamic",
  "exemplar_dataset_id": "<uuid>",
  "test_dataset_id": "<uuid>",
  "provider_mode": "mock",
  "model_name": null,
  "k": 3,
  "shot_counts": [0, 1, 3, 5, 8],
  "selection_mode": "dynamic",
  "seed": 42,
  "timeout_seconds": 15.0,
  "max_retries": 3,
  "step_limit": 300,
  "token_budget": 120000
}
```
  - Valid `task_type`: `static_vs_dynamic`, `shot_curve`, `order_effects`, `leakage_check`.
  - Valid `provider_mode`: `mock`, `openai`.
  - `shot_curve` requires at least 50 test items.
- **202 Accepted:** `{ "id": "<run_id>", "status": "queued" }`
- **400 Bad Request:** `INSUFFICIENT_TEST_ITEMS`
- **404 Not Found:** `DATASET_NOT_FOUND`

### `GET /api/experiments/{run_id}`
Returns full run metadata, status (`queued`, `running`, `completed`, `cancelled`, `failed`), summary JSON, error details, and artifact descriptors.
- **404 Not Found:** `RUN_NOT_FOUND`

### `GET /api/experiments/{run_id}/results`
Paginated per-item evaluation outcomes.
- **Query params:** `limit` (`1–500`, default `100`), `offset` (`>=0`, default `0`).
- **200 OK:** `{ "run_id": "...", "total": 100, "results": [...] }`

### `GET /api/experiments/{run_id}/traces`
Paginated structured guardrail and execution trace events ordered by `sequence ASC`.
- **Query params:** `limit` (`1–500`, default `100`), `offset` (`>=0`, default `0`).
- **200 OK:** `{ "run_id": "...", "total": 152, "events": [...] }`

### `POST /api/experiments/{run_id}/cancel`
Signals cooperative cancellation to an active run.
- **200 OK:** `{ "run_id": "...", "cancel_requested": true | false }`
- **404 Not Found:** `RUN_NOT_FOUND`

### `GET /api/experiments/{run_id}/artifacts/{name}`
Streams a saved artifact file (e.g., `report.json`, `shot_curve.png`) with its recorded MIME type.
- **404 Not Found:** `ARTIFACT_NOT_FOUND` or `ARTIFACT_MISSING`
