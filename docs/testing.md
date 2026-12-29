# Testing & Verification

FewShotLab is verified across four layers: backend unit/guardrail tests (`pytest`), CLI task verification, frontend strict typecheck & production build, and live end-to-end Docker Compose smoke tests.

## Automated Backend Test Suite (`pytest`)

Located in [backend/tests/](../backend/tests/). All **26 tests** run offline using `DeterministicMockProvider`, CC0-1.0 demo datasets loaded via [conftest.py](../backend/tests/conftest.py), and an isolated temporary SQLite DB + artifact store for API integration tests.

### API Integration, Security & Edge Cases (`tests/test_api_and_security.py` — 9 tests)

| Test Name | Validates |
| --- | --- |
| `test_api_health_and_settings_hide_secrets` | Health check + raw `OPENAI_API_KEY` never exposed in `/api/settings` |
| `test_api_datasets_and_leakage_audit` | Dataset list/create/409 duplicate, clean leakage audit, and 404 on missing IDs |
| `test_api_exemplars_crud_validation_and_import_export` | Full CRUD, whitespace/label/licence 422 validation, 409 duplicate on POST & PATCH, intra-batch duplicate JSONL import, and valid JSONL export |
| `test_api_experiments_end_to_end_and_error_contracts` | 404 on missing run sub-resources, 400 on missing OpenAI key or `<50` shot-curve items, `shot_counts` validation, full `shot_curve` PNG magic bytes, pagination, and leaked run failing closed with persisted traces |
| `test_artifact_store_blocks_traversal_and_sibling_prefix` | Blocks `../` traversal and sibling prefix bypass (`/artifacts_evil`) |
| `test_secret_redaction_preserves_token_counts_and_masks_auth_tokens` | Redacts `access_token`, `auth_token`, `api_key`, `Bearer sk-*` while keeping `prompt_tokens`/`completion_tokens` |
| `test_guardrail_retry_exhaustion` | Raises `TransientProviderError` and emits `retry_exhausted` |
| `test_evaluate_condition_cooperative_cancellation` | Stops cleanly on `cancel_check` and emits `run_cancelled` |
| `test_selector_and_normalization_edge_cases` | `k=0`, `k > bank`, `reversed` ordering, NFKC normalization, `estimate_tokens` |

### Tasks 1–5 (`tests/test_tasks_1_to_5.py` — 10 tests)

| Test Name | Validates |
| --- | --- |
| `test_task1_exemplar_bank_success` | 24 demo exemplars, 24 unique normalized hashes, all `CC0-1.0` |
| `test_task1_exemplar_validation_failure` | Rejects disallowed label via Pydantic `ValidationError` |
| `test_task2_static_vs_dynamic_success` | Evaluates 20 items; dynamic accuracy ≥ static accuracy |
| `test_task2_selector_invalid_mode_failure` | Raises `ValueError` on unsupported selection mode |
| `test_task3_shot_curve_success` | Evaluates `(0, 1, 3, 5, 8)` on all 50 items and renders PNG chart (>1 KB) |
| `test_task3_shot_curve_rejects_fewer_than_50_items` | Rejects 49-item held-out sets cleanly |
| `test_task4_order_effects_success_and_deterministic_shuffle` | Verifies `original`/`reversed`/`shuffled` and deterministic seed repeatability |
| `test_task4_invalid_ordering_failure` | Raises `ValueError` on unsupported ordering |
| `test_task5_leakage_clean_success` | Confirms demo bank and held-out set have 0 overlaps |
| `test_task5_leakage_blocks_contaminated_run` | Detects uppercased/punctuated duplicate and blocks run with `LeakageDetectedError` |

### Guardrails & Stretch Task (`tests/test_guardrails_and_stretch.py` — 7 tests)

| Test Name | Validates |
| --- | --- |
| `test_guardrail_step_limit` | Enforces `step_limit=2` and records `step_limit_reached` |
| `test_guardrail_timeout` | Times out slow call (`0.2s > 0.05s`) and records `provider_timeout` |
| `test_guardrail_retry_recovers_on_transient_error` | Recovers after 2 transient errors with `provider_retry` trace events |
| `test_guardrail_token_budget_rejection` | Rejects request exceeding remaining budget and records `budget_rejected` |
| `test_guardrail_output_validation_quarantine` | Quarantines invalid output label and records `output_quarantined` |
| `test_guardrail_secret_redaction` | Redacts `Bearer sk-...` and inline `sk-...` strings |
| `test_stretch_topic1_agent_loop` | Topic 1 agent loop routes billing ticket and emits trace events |

## Verification Commands

### Backend Compile & Pytest
```powershell
cd backend
.\.venv\Scripts\python.exe -m compileall -q app tests alembic cli.py
.\.venv\Scripts\pytest.exe -v
```

### Backend CLI Tasks
```powershell
cd backend
.\.venv\Scripts\python.exe cli.py task1
.\.venv\Scripts\python.exe cli.py task2
.\.venv\Scripts\python.exe cli.py task3
.\.venv\Scripts\python.exe cli.py task4
.\.venv\Scripts\python.exe cli.py task5
.\.venv\Scripts\python.exe cli.py guardrails
.\.venv\Scripts\python.exe cli.py stretch
```

### Frontend Typecheck & Production Build
```powershell
cd frontend
npm run build   # executes: tsc && vite build
```

### Docker Compose Smoke Test
```powershell
docker compose config --quiet
docker compose up -d --build --wait --wait-timeout 90
# Probe backend, seeded datasets, export, nginx health, proxy, and SPA HTML
Invoke-RestMethod http://127.0.0.1:8000/api/health
Invoke-RestMethod http://127.0.0.1:8000/api/settings
Invoke-RestMethod http://127.0.0.1:8000/api/datasets
Invoke-RestMethod http://127.0.0.1:5173/api/health
docker compose ps
```

## Latest Verified Results

- **Backend `compileall`:** Exit `0` (fixed pre-existing unterminated string literal in `backend/app/api/exemplars.py` line 165).
- **Backend `pytest -v`:** **26 passed** in `6.97s` (`exit 0`).
- **Backend CLI (`task1`, `task5`, `guardrails`, `stretch`):** All exited `0`.
- **Frontend `npm run build`:** Exit `0` (`dist/assets/index-CSSMtGwW.css` `16.07 kB` / `4.29 kB` gzipped; `dist/assets/index-TRPnwIPR.js` `172.09 kB` / `53.01 kB` gzipped).
- **Live QA & Security Fixes Verified:**
  - `LocalArtifactStore.resolve_path()` switched to `Path.is_relative_to()` (prevents sibling-prefix traversal).
  - `GET /api/datasets/leakage-check` returns `404 DATASET_NOT_FOUND` on missing IDs (previously returned false-positive `clean: true`).
  - `GET /api/experiments/{id}/results` and `/traces` return `404 RUN_NOT_FOUND` on missing run IDs.
  - `POST`/`PATCH /api/exemplars` reject whitespace-only `input_text` (`422`), 1-char `licence` (`422`), and duplicate normalized hashes (`409` instead of `500 IntegrityError`).
  - `POST /api/exemplars/import` deduplicates intra-batch rows using `seen_hashes` (prevents `500 IntegrityError`).
  - `POST /api/experiments` fails fast (`400 PROVIDER_NOT_CONFIGURED`) if `provider_mode=openai` without `OPENAI_API_KEY`, and validates `shot_counts`.
  - `ExperimentWorker` now persists `TraceEvent` rows on failed runs (`LeakageDetectedError` / unexpected exceptions).
  - `redact_secrets()` masks `access_token` / `auth_token` while preserving numeric `prompt_tokens` / `completion_tokens`.
  - `ResultsTracesPage` stops polling on terminal statuses, resets stale state on run switch, surfaces failure error banners, and adds a Cancel button for active runs; `DatasetsLeakagePage` displays API errors clearly.
