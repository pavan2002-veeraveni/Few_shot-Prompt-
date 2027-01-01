# FewShotLab — Topic 8 Few-Shot Prompting Assessment Workbench

Full-stack, runnable assessment platform implementing all five Topic 8 Few-Shot Prompting tasks, all six required runtime guardrails, structured tracing, a Topic 1 agent-loop stretch task, and a strict tool registry, dispatcher, bounded execution loop, and controlled parallel executor.

- **Live Production App (Vercel Services — Beta):** https://fewshot-assessment-workbench.vercel.app
- **Public GitHub Repository:** https://github.com/pavan2002-veeraveni/few--shot-prompting-
- **Video Demo (Loom / YouTube):** *Pending manual recording & upload — see [docs/video_demonstration.md](docs/video_demonstration.md) for the complete script and checklist.*

## Architecture

- **Frontend (`frontend/`):** React 18 + TypeScript + Vite SPA with custom dark workbench CSS communicating strictly with `/api/*`. Never holds provider keys or calls model providers directly.
- **Backend (`backend/`):** Python 3.11+ FastAPI + Pydantic v2 + SQLAlchemy 2.0 + Alembic migrations.
  - Core evaluation engine (`app/core/`): `normalization.py`, `providers.py`, `selector.py`, `leakage.py`, `guardrails.py`, `evaluation.py`, `plotting.py`.
  - Controlled agent & tool execution (`app/core/`): `tool_registry.py`, `tool_dispatcher.py`, `parallel_executor.py`, `agent_stretch.py`.
- **Database:** PostgreSQL 16 via `docker-compose.yml` (with SQLite fallback for local CLI/pytest and ephemeral `/tmp` SQLite on Vercel when `DATABASE_URL` is unset).
- **Providers:** Deterministic credential-free mock provider (`DeterministicMockProvider`, clearly marked `is_mock: true`) by default; real `OpenAIProvider` enabled explicitly via `OPENAI_API_KEY` environment variable only.
- **RBAC (Role-Based Access Control):** Full authentication (`scrypt` password hashing + HMAC-SHA256 Bearer tokens) and role enforcement across backend API routes, resource ownership, tool dispatcher permissions, audit logs, and role-gated frontend views (`admin`, `researcher`, `viewer`).
  - Demo accounts (seeded via env-overridable `SEED_*_PASSWORD`): `admin` / `Admin@123`, `researcher` / `Research@123`, `viewer` / `Viewer@123`.
  - Public routes: `GET /api/health`, `POST /api/auth/login`. Admin-only routes: `/api/auth/users`, `/api/auth/audit-logs`.

## Dependency Pinning & Reproducibility

- **Backend Production:** [backend/requirements.txt](backend/requirements.txt) — exact `==` pins (`python-3.11` in [backend/runtime.txt](backend/runtime.txt); Python `3.11` marker for `numpy==2.4.6` vs `3.12+` `numpy==2.6.0`).
- **Backend Dev/Test/Audit:** [backend/requirements-dev.txt](backend/requirements-dev.txt) — exact `==` pins for `pytest`, `pytest-cov`, `httpx`, and `pip-audit`.
- **Frontend:** [frontend/package-lock.json](frontend/package-lock.json) (`npm ci` enforced in Docker & CI; `"engines": { "node": ">=20.0.0" }`). `npm audit --omit=dev` reports **0 production vulnerabilities** (dev-only `esbuild`/`vite` advisory requires a major Vite v8 upgrade).

## Quick Start (Docker Compose)

```powershell
Copy-Item .env.example .env
# Optional if defaults 5432/8000/5173 are busy:
# $env:POSTGRES_PORT="5434"; $env:BACKEND_PORT="8002"; $env:FRONTEND_PORT="5176"
docker compose up -d --build --wait
```
- Frontend: `http://localhost:5173` (or `FRONTEND_PORT`)
- Backend API Docs: `http://localhost:8000/docs` (or `BACKEND_PORT`)

## Local CLI & Verification Commands

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt

# Run automated tests with coverage (saved in ../evidence/pytest_output.txt)
.\.venv\Scripts\pytest.exe -v --cov=app --cov-report=term-missing

# Run individual assessment tasks (saves artifacts in ../evidence/)
.\.venv\Scripts\python.exe cli.py task1       # Exemplar bank validation
.\.venv\Scripts\python.exe cli.py task2       # Static vs dynamic comparison
.\.venv\Scripts\python.exe cli.py task3       # 0/1/3/5/8 shot curve on 50 held-out items + PNG plot
.\.venv\Scripts\python.exe cli.py task4       # Original vs reversed vs seeded-shuffled order effects
.\.venv\Scripts\python.exe cli.py task5       # Exact & normalized-hash leakage check
.\.venv\Scripts\python.exe cli.py guardrails  # Step limit, timeout, retry, token budget, validation quarantine
.\.venv\Scripts\python.exe cli.py stretch     # Topic 1 agent loop showing behavior_changed=true
.\.venv\Scripts\python.exe cli.py tool_agent  # Bounded multi-step tool loop + parallel batch execution
```

## Environment Variables (Names Only)

- `DATABASE_URL` / `POSTGRES_URL` (optional; defaults to SQLite locally)
- `DEFAULT_PROVIDER` (`mock` or `openai`)
- `OPENAI_API_KEY` (required only when `provider_mode=openai`)
- `OPENAI_MODEL`, `OPENAI_EMBEDDING_MODEL`
- `DEFAULT_TIMEOUT_SECONDS`, `DEFAULT_MAX_RETRIES`, `DEFAULT_STEP_LIMIT`, `DEFAULT_TOKEN_BUDGET`, `MAX_CONCURRENT_RUNS`
- `SYNC_EXECUTION` (auto-enabled on Vercel serverless)

## Traces & Evidence Artifacts

Structured JSON traces in [`traces/`](traces/):
- `traces/01_static_vs_dynamic_trace.json` — Task 2 comparison outcomes (`static=0.40`, `dynamic=0.98`, `delta=+0.58`)
- `traces/02_guardrails_trace.json` — All 5 runtime guardrail enforcement & recovery traces
- `traces/03_stretch_agent_trace.json` — Topic 1 stretch trace (`behavior_changed: true`: `technical` → `billing`)
- `traces/04_tool_dispatch_parallel_trace.json` — Bounded multi-step tool dispatch + parallel `check_leakage`/`select_exemplars` batch

Additional outputs in [`evidence/`](evidence/): `pytest_output.txt`, `task1_exemplar_bank.json`, `task2_static_vs_dynamic.json`, `task3_shot_curve.json`, `task3_shot_curve.png`, `task4_order_effects.json`, `task5_leakage_check.json`, `guardrails_evidence.json`, `stretch_agent_trace.json`, `tool_agent_trace.json`, `secret_hygiene_check.txt`.

## Observed `pytest` Output (35 Passed, 93% Coverage)

Full output captured in [evidence/pytest_output.txt](evidence/pytest_output.txt):

```text
============================= test session starts =============================
platform win32 -- Python 3.13.15, pytest-9.2.0, pluggy-1.7.0
plugins: anyio-4.16.0, platformdirs-4.16.0, cov-7.1.0
collected 35 items

tests/test_api_and_security.py::test_api_health_and_settings_hide_secrets PASSED [  2%]
tests/test_api_and_security.py::test_api_datasets_and_leakage_audit PASSED [  5%]
tests/test_api_and_security.py::test_api_exemplars_crud_validation_and_import_export PASSED [  8%]
tests/test_api_and_security.py::test_api_experiments_end_to_end_and_error_contracts PASSED [ 11%]
tests/test_api_and_security.py::test_artifact_store_blocks_traversal_and_sibling_prefix PASSED [ 14%]
tests/test_api_and_security.py::test_secret_redaction_preserves_token_counts_and_masks_auth_tokens PASSED [ 17%]
tests/test_api_and_security.py::test_guardrail_retry_exhaustion PASSED   [ 20%]
tests/test_api_and_security.py::test_evaluate_condition_cooperative_cancellation PASSED [ 22%]
tests/test_api_and_security.py::test_selector_and_normalization_edge_cases PASSED [ 25%]
tests/test_guardrails_and_stretch.py::test_guardrail_step_limit PASSED   [ 28%]
tests/test_guardrails_and_stretch.py::test_guardrail_timeout PASSED      [ 31%]
tests/test_guardrails_and_stretch.py::test_guardrail_retry_recovers_on_transient_error PASSED [ 34%]
tests/test_guardrails_and_stretch.py::test_guardrail_token_budget_rejection PASSED [ 37%]
tests/test_guardrails_and_stretch.py::test_guardrail_output_validation_quarantine PASSED [ 40%]
tests/test_guardrails_and_stretch.py::test_guardrail_secret_redaction PASSED [ 42%]
tests/test_guardrails_and_stretch.py::test_stretch_topic1_agent_loop PASSED [ 45%]
tests/test_rbac.py::test_password_hashing_and_token_tamper_rejection PASSED [ 48%]
tests/test_rbac.py::test_unauthenticated_requests_rejected_except_health_and_login PASSED [ 51%]
tests/test_rbac.py::test_viewer_researcher_admin_permissions_and_audit_trail PASSED [ 54%]
tests/test_rbac.py::test_rbac_user_bridges_to_tool_dispatcher PASSED     [ 57%]
tests/test_tasks_1_to_5.py::test_task1_exemplar_bank_success PASSED      [ 60%]
tests/test_tasks_1_to_5.py::test_task1_exemplar_validation_failure PASSED [ 62%]
tests/test_tasks_1_to_5.py::test_task2_static_vs_dynamic_success PASSED  [ 65%]
tests/test_tasks_1_to_5.py::test_task2_selector_invalid_mode_failure PASSED [ 68%]
tests/test_tasks_1_to_5.py::test_task3_shot_curve_success PASSED         [ 71%]
tests/test_tasks_1_to_5.py::test_task3_shot_curve_rejects_fewer_than_50_items PASSED [ 74%]
tests/test_tasks_1_to_5.py::test_task4_order_effects_success_and_deterministic_shuffle PASSED [ 77%]
tests/test_tasks_1_to_5.py::test_task4_invalid_ordering_failure PASSED   [ 80%]
tests/test_tasks_1_to_5.py::test_task5_leakage_clean_success PASSED      [ 82%]
tests/test_tasks_1_to_5.py::test_task5_leakage_blocks_contaminated_run PASSED [ 85%]
tests/test_tool_dispatch_and_parallel.py::test_registry_lists_tools_and_exports_openai_schemas PASSED [ 88%]
tests/test_tool_dispatch_and_parallel.py::test_dispatcher_valid_execution_and_error_paths PASSED [ 91%]
tests/test_tool_dispatch_and_parallel.py::test_dispatcher_timeout_exception_retry_and_bad_output PASSED [ 94%]
tests/test_tool_dispatch_and_parallel.py::test_parallel_executor_real_concurrency_order_and_partial_failure PASSED [ 97%]
tests/test_tool_dispatch_and_parallel.py::test_bounded_tool_agent_loop_and_limits PASSED [100%]

TOTAL                                 1759    128    93%
============================= 35 passed in 24.51s =============================
```

### Task 4 Real Order Effects (`k=8`, `seed=42`, `dynamic`)
- `original`: **`1.00`** (`50/50`)
- `reversed`: **`0.94`** (`47/50`, delta **`-0.06`**)
- `shuffled`: **`0.94`** (`47/50`, delta **`-0.06`**)

## Reflection (~300 Words)

Building FewShotLab for Topic 8 demonstrated how cleanly separating core evaluation logic from HTTP, persistence, and provider adapters makes an AI workbench testable, reproducible, and portable across local CLI, Docker Compose, GitHub Actions, and Vercel Services. All five required tasks—exemplar curation, static vs. dynamic selection, the 50-item shot curve with Matplotlib plotting, ordering sensitivity, and fail-closed leakage auditing—share a single `app/core/` engine, so unit tests, API integration tests, and CLI runs verify identical behavior.

Incorporating evaluator feedback surfaced important engineering improvements beyond the baseline mock evaluation. First, pinning exact dependency versions (`requirements.txt` for production, `requirements-dev.txt` for test/audit tooling, plus `frontend/package-lock.json`) eliminates silent version drift while keeping Python 3.11 (Docker/CI/Vercel) and Python 3.13 (local) compatible. Second, adding a centralized `ToolRegistry`, strict Pydantic-validated `ToolDispatcher`, `ParallelToolExecutor`, and bounded `run_bounded_tool_agent_loop()` resolved role overlap between reasoning, validation, authorization, concurrency, and persistence—proving real parallel speedup with deterministic result ordering, partial-failure isolation, idempotency deduplication, and zero traceback leakage. Third, checking the real Topic 1 stretch loop across the held-out set produced an authentic trace where dynamic 3-shot prompting flipped a billing ticket from `sre-tier2-queue` (`technical`, 0-shot) to `finance-ops-queue` (`billing`, 3-shot).

The most instructive defects came from testing failure paths: a sibling-prefix path-traversal vulnerability in `LocalArtifactStore`, false-positive leakage checks on missing dataset IDs, intra-batch JSONL duplicate `500` crashes, and an N+1 dataset count query. Key remaining limitations include evaluating against a live `OPENAI_API_KEY`, attaching persistent Neon Postgres on Vercel instead of ephemeral `/tmp` SQLite, resolving the dev-only Vite/esbuild audit advisory via a planned major upgrade, and completing the recorded video walkthrough documented in `docs/video_demonstration.md`.
