# Codebase Reference

Complete directory and module map for the `fewshot-assessment-workbench` repository.

## Top-Level Structure

```text
fewshot-assessment-workbench/
├── .github/
│   └── workflows/
│       └── ci-cd.yml            # Single 5-job GitHub Actions CI/CD pipeline
├── .dockerignore                # Excludes .venv, node_modules, .env, DBs, artifacts, evidence
├── .env.example                 # Safe environment variable template (no secrets)
├── .gitignore                   # Ignores caches, .venv, node_modules, dist, .env, *.db
├── docker-compose.yml           # 3-service production Compose stack (db, backend, frontend)
├── README.md                    # Project overview and quick start
├── data/                        # Licence-safe CC0-1.0 demo datasets
│   ├── exemplars.jsonl          # 24 curated exemplar tickets (balanced across 4 classes)
│   └── test_set_50.jsonl        # 50 held-out test tickets (zero overlap with exemplars)
├── docs/                        # Engineering documentation (this folder)
├── evidence/                    # Generated CLI verification JSON/PNG outputs
├── backend/                     # FastAPI + SQLAlchemy + Alembic + Core evaluation engine
└── frontend/                    # React 18 + TypeScript + Vite SPA + Nginx proxy config
```

## Backend (`backend/`)

| Path | Responsibility |
| --- | --- |
| `backend/Dockerfile` | Multi-stage `python:3.11-slim` production build with isolated `/opt/venv`, non-root `appuser`, `/data` mount, and `/api/health` healthcheck |
| `backend/entrypoint.sh` | Startup script running `alembic upgrade head` (when `RUN_MIGRATIONS=true`) before `exec "$@"` |
| `backend/alembic.ini` | Alembic config (`prepend_sys_path = .`, default SQLite URL overridden by `DATABASE_URL`) |
| `backend/alembic/env.py` | Online/offline migration runner binding `Base.metadata` and `DATABASE_URL` |
| `backend/alembic/versions/0001_initial_schema.py` | Initial DDL creating all 6 tables, unique constraints, and indexes |
| `backend/requirements.txt` | Direct Python dependencies (`fastapi`, `uvicorn[standard]`, `pydantic`, `sqlalchemy`, `alembic`, `psycopg2-binary`, `numpy`, `matplotlib`, `openai`, `pytest`, `httpx`) |
| `backend/cli.py` | Standalone CLI runner for `task1`–`task5`, `guardrails`, and `stretch` writing to `evidence/` |

### Application Layer (`backend/app/`)

| Path | Responsibility |
| --- | --- |
| `app/config.py` | Frozen `Settings` dataclass loading env vars (`DATABASE_URL`, provider config, guardrail limits, `allowed_labels`) |
| `app/db.py` | SQLAlchemy 2.0 engine, `SessionLocal`, `Base`, and `get_db()` FastAPI dependency (handles SQLite `check_same_thread`) |
| `app/models.py` | ORM models: `Dataset`, `DatasetItem`, `ExperimentRun`, `ExperimentResult`, `TraceEvent`, `Artifact` |
| `app/schemas.py` | Pydantic v2 request schemas: `ExemplarCreate`, `ExemplarUpdate`, `DatasetCreate`, `ExperimentCreate` |
| `app/main.py` | FastAPI app factory, lifespan hook (`create_all` + idempotent demo seeding from `/data`), CORS, and router registration |

### API Routers (`backend/app/api/`)

| Path | Endpoints Prefix | Responsibility |
| --- | --- | --- |
| `api/health.py` | `/api/health` | Executes `SELECT 1` to report API & database connectivity |
| `api/settings.py` | `/api/settings` | Exposes safe runtime settings without secrets |
| `api/exemplars.py` | `/api/exemplars` | List, create, patch, delete, JSONL bulk import, and JSONL export |
| `api/datasets.py` | `/api/datasets` | List datasets, create dataset, and run train/test leakage audit |
| `api/experiments.py` | `/api/experiments` | List runs, queue new runs (`202`), fetch run detail/results/traces, cancel run, download artifact |

### Core Evaluation Engine (`backend/app/core/`)

| Path | Responsibility |
| --- | --- |
| `core/normalization.py` | `normalize_text()` (NFKC, lowercase, punctuation strip), `content_hash()` (SHA-256), `estimate_tokens()` (~4 chars/token) |
| `core/providers.py` | `ModelProvider` ABC, `DeterministicMockProvider` (64-d lexical-hash vectors + recency/plateau modeling), `OpenAIProvider` (lazy SDK import), `build_provider()` |
| `core/selector.py` | `ExemplarRecord`, `ExemplarSelector` (`static` / `dynamic` cosine similarity), `apply_ordering()` (`original`, `reversed`, `shuffled`) |
| `core/leakage.py` | `check_leakage()` exact + normalized-hash comparator, `LeakageReport`, `LeakageDetectedError` |
| `core/guardrails.py` | `GuardrailConfig`, `GuardrailController`, `TraceCollector`, `redact_secrets()`, and typed `GuardrailError` subclasses |
| `core/evaluation.py` | `build_fewshot_messages()`, `evaluate_condition()`, `run_static_vs_dynamic()`, `run_shot_curve()`, `run_order_effects()` |
| `core/plotting.py` | Headless Matplotlib (`Agg`) renderer producing `shot_curve.png` accuracy curve plots |
| `core/agent_stretch.py` | Topic 1 goal-driven ticket routing loop comparing 0-shot vs. dynamic k-shot actions |

### Services (`backend/app/services/`)

| Path | Responsibility |
| --- | --- |
| `services/seed.py` | `seed_demo_datasets()` idempotently loads `exemplars.jsonl` and `test_set_50.jsonl` |
| `services/artifact_store.py` | `LocalArtifactStore` saves/hashes JSON and binary artifacts with path-traversal validation |
| `services/experiment_service.py` | `ExperimentWorker` bounded background executor with cooperative cancellation events and DB persistence |

### Tests (`backend/tests/`)

| Path | Responsibility |
| --- | --- |
| `tests/conftest.py` | Fixtures: `demo_exemplars`, `demo_test_50`, `mock_provider` |
| `tests/test_tasks_1_to_5.py` | 10 unit/integration tests covering success & failure modes for Tasks 1–5 |
| `tests/test_guardrails_and_stretch.py` | 7 tests covering all 6 runtime guardrails plus Topic 1 agent stretch task |

## Frontend (`frontend/`)

| Path | Responsibility |
| --- | --- |
| `frontend/Dockerfile` | 4-stage build (`deps`, `dev`, `builder`, `runtime`) serving static Vite dist via unprivileged Nginx |
| `frontend/nginx.conf.template` | Nginx config template substituting `${BACKEND_URL}` at container start, security headers, gzip, caching, SPA fallback |
| `frontend/package.json` | React 18.3, React DOM 18.3, TypeScript 5.5, Vite 5.4, `@vitejs/plugin-react` |
| `frontend/package-lock.json` | Locked dependency tree for deterministic `npm ci` installs |
| `frontend/tsconfig.json` | Strict TS config scoped to `src/` with `"typeRoots": ["./node_modules/@types"]` |
| `frontend/vite.config.ts` | Vite React plugin + dev proxy forwarding `/api` to `VITE_API_URL` |
| `frontend/index.html` | HTML entry loading `Inter` and `JetBrains Mono` fonts with system fallbacks |
| `src/main.tsx` | React 18 `createRoot` mount importing `index.css` |
| `src/index.css` | Full custom CSS design system (tokens, layout, KPI cards, alerts, badges, tables, forms, responsive rules) |
| `src/types/index.ts` | TypeScript interfaces: `DatasetSummary`, `ExemplarItem`, `ExperimentRunSummary`, `SafeSettings` |
| `src/api/client.ts` | Typed `fetch("/api/...")` client covering all backend endpoints |
| `src/App.tsx` | Sticky sidebar shell with brand mark, SVG nav icons, active state, and tab switching |
| `src/pages/OverviewPage.tsx` | Health & readiness KPIs, mock-mode banner, clickable recent runs table, empty state |
| `src/pages/ExemplarBankPage.tsx` | Task 1 exemplar CRUD form, inline feedback, color-coded label badges, JSONL export |
| `src/pages/DatasetsLeakagePage.tsx` | Task 5 dataset inventory, leakage audit trigger, pass/fail banner, JSON report well |
| `src/pages/ExperimentsPage.tsx` | Tasks 2–5 launch console and clickable Task Reference Guide cards |
| `src/pages/ResultsTracesPage.tsx` | Polling results viewer (1.5 s), artifact links, inline `shot_curve.png` preview, trace table |
| `src/pages/SettingsPage.tsx` | Safe read-only provider/limit key-value cards, label pill list, and raw API payload |
