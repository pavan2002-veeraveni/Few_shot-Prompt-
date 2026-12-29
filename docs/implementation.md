# Implementation Guide

This document details how each core subsystem in FewShotLab is implemented across the backend evaluation engine, runtime guardrails, CLI, and frontend UI.

## 1. Text Normalization, Deduplication & Token Estimation

Implemented in [backend/app/core/normalization.py](../backend/app/core/normalization.py):
- `normalize_text(text)`: Applies Unicode `NFKC` normalization, lowercases, replaces non-word/non-space characters with spaces, and collapses whitespace.
- `content_hash(text)`: Returns the SHA-256 hex digest of `normalize_text(text)`. Used both for dataset item deduplication (`uq_dataset_item_hash`) and normalized leakage detection.
- `estimate_tokens(text)`: Conservative heuristic `max(1, (len(text) + 3) // 4)` (~4 chars/token) used for pre-call token budget checks.

## 2. Model Providers

Implemented in [backend/app/core/providers.py](../backend/app/core/providers.py) behind the `ModelProvider` abstract base class (`embed()` and `complete()`):

- **`DeterministicMockProvider` (default):**
  - Produces L2-normalized 64-dimensional vectors using 4 class-lexicon anchor dimensions (`billing`, `technical`, `account`, `shipping`) plus 60 hashed token buckets.
  - Simulates realistic few-shot behavior: noisy 0-shot baseline, stronger accuracy with semantically similar dynamic shots, diminishing returns past 5 shots (`shot_scale = 0.25`), and recency weighting (`0.75 + 0.65 * (idx+1)/n_shots`) so ordering visibly affects outputs.
  - Supports fault-injection constructor flags (`fail_first_n`, `sleep_seconds`, `force_invalid_output`) for deterministic guardrail tests and CLI demonstrations.
- **`OpenAIProvider` (opt-in via `OPENAI_API_KEY`):**
  - Lazily imports `openai.OpenAI` so mock mode requires no live SDK client.
  - Maps transient HTTP/network failures (`429`, `rate limit`, `502`, `503`, `504`, `connection`) to `TransientProviderError` so `GuardrailController` automatically retries with exponential backoff.

## 3. Few-Shot Tasks (1–5)

### Task 1 — Exemplar Bank
- Validates labels against `("billing", "technical", "account", "shipping")` using Pydantic (`ExemplarCreate`) and enforces `min_length=3, max_length=2000` on ticket text.
- Deduplicates via `content_hash`; supports single CRUD, bulk JSONL import (reporting line-by-line errors without aborting valid rows), and JSONL export (`GET /api/exemplars/export`).

### Task 2 — Static vs. Dynamic Selection (`run_static_vs_dynamic`)
- `ExemplarSelector.select()` caches bank embeddings on first call.
- `static` takes the first `k` exemplars in bank order (`self.bank[:k]`).
- `dynamic` computes cosine similarity between query embedding and all bank embeddings, selecting the top-`k` indices via `np.argsort(-sims)[:k]`.
- Returns summaries, per-item outcomes, and `accuracy_delta_dynamic_minus_static`.

### Task 3 — Shot Curve (`run_shot_curve`)
- Strictly enforces `len(test_items) >= 50` (both in API `400 INSUFFICIENT_TEST_ITEMS` and core `ValueError`).
- Evaluates the fixed 50-item held-out set across `shot_counts=(0, 1, 3, 5, 8)` using a higher default guardrail budget (`step_limit=500`, `token_budget=250000`).
- Renders `shot_curve.png` via headless Matplotlib (`Agg` backend in [plotting.py](../backend/app/core/plotting.py)) and stores it as a SHA-256 hashed artifact.

### Task 4 — Order Effects (`run_order_effects`)
- Compares `original`, `reversed`, and deterministically `shuffled` (`random.Random(seed).shuffle(...)`) ordering for the selected exemplars (default `k=5`).
- Reports accuracy per condition plus `deltas_vs_original` for `reversed` and `shuffled`.

### Task 5 — Leakage Check (`check_leakage`)
- Compares every test item against the exemplar bank using both exact string lookup and normalized SHA-256 hash lookup.
- Returns `LeakageReport` with `clean`, `overlap_count`, and detailed `overlaps` (`match_type`: `"exact"` or `"normalized_hash"`).
- `evaluate_condition()` invokes `check_leakage()` before any provider call and raises `LeakageDetectedError` (`DATA_LEAKAGE_DETECTED`) if contaminated.

## 4. Six Runtime Guardrails

Implemented in [backend/app/core/guardrails.py](../backend/app/core/guardrails.py):

| Guardrail | Mechanism | Error Code | Trace Event |
| --- | --- | --- | --- |
| 1. Hard Step Limit | Increments `steps_used`, halts at `step_limit` (default `300`) | `STEP_LIMIT_EXCEEDED` | `step_limit_reached` |
| 2. Per-Call Timeout | `ThreadPoolExecutor(max_workers=1)` `fut.result(timeout=...)` (default `15.0s`) | `CALL_TIMEOUT` | `provider_timeout` |
| 3. Bounded Retry + Backoff | Retries `TransientProviderError` up to `max_retries` (`3`) with exponential delay capped at `max_backoff_seconds` + deterministic jitter | `TRANSIENT_PROVIDER_ERROR` | `provider_retry` / `retry_exhausted` |
| 4. Token Budget | Pre-call reservation against `token_budget` (default `120000`) | `TOKEN_BUDGET_EXCEEDED` | `budget_reserved` / `budget_rejected` |
| 5. Output Validation / Quarantine | Strips punctuation/casing, checks membership in `allowed_labels` | `INVALID_MODEL_OUTPUT` | `output_validated` / `output_quarantined` |
| 6. Secret Redaction | Recursively scrubs `sk-*`, `Bearer`, `api_key`, and sensitive dict keys before storing traces | — | Applied to every trace event |

## 5. Topic 1 Agent Stretch Task

Implemented in [backend/app/core/agent_stretch.py](../backend/app/core/agent_stretch.py):
- Routes incoming support tickets to one of four operations queues (`finance-ops-queue`, `sre-tier2-queue`, `identity-security-queue`, `logistics-fulfillment-queue`).
- Executes a 0-shot step followed by a dynamic `k`-shot step through `GuardrailController` and reports `behavior_changed` along with full trace events.

## 6. Background Worker & Artifact Store

- **`ExperimentWorker`** ([backend/app/services/experiment_service.py](../backend/app/services/experiment_service.py)): Runs queued experiments on daemon threads bounded by `threading.Semaphore(settings.max_concurrent_runs)`. Tracks per-run `threading.Event` flags for cooperative cancellation via `POST /api/experiments/{run_id}/cancel`.
- **`LocalArtifactStore`** ([backend/app/services/artifact_store.py](../backend/app/services/artifact_store.py)): Persists JSON reports and PNG charts under `ARTIFACT_DIR/<run_id>/<filename>`, returning `(storage_key, sha256_digest)` and rejecting path traversal attempts.

## 7. Frontend Design System & UI

- Pure custom CSS design system in [frontend/src/index.css](../frontend/src/index.css) with zero extra UI library dependencies (~`4.29 kB` gzipped).
- Layered dark slate-navy palette with ambient radial gradients, hairline borders, `Inter` + `JetBrains Mono` typography, tabular numerals, color-coded ticket label pills, pulsing status indicators, subtle tab transitions, and responsive mobile nav below `900px`.
- Zero client-side secret handling; `ResultsTracesPage` polls every `1.5s` and embeds `shot_curve.png` directly when present in run artifacts.

## 8. CLI Reference (`backend/cli.py`)

Run from `backend/` using the virtual environment:

```powershell
.\.venv\Scripts\python.exe cli.py <command> [--provider mock|openai] [--data-dir ../data] [--out-dir ../evidence]
```

| Command | Output File(s) in `evidence/` |
| --- | --- |
| `task1` | `task1_exemplar_bank.json` |
| `task2` | `task2_static_vs_dynamic.json` |
| `task3` | `task3_shot_curve.json`, `task3_shot_curve.png` |
| `task4` | `task4_order_effects.json` |
| `task5` | `task5_leakage_check.json` |
| `guardrails` | `guardrails_evidence.json` |
| `stretch` | `stretch_agent_trace.json` |
