# System Architecture & Design

FewShotLab is a containerized, three-tier full-stack web application designed for reproducible few-shot prompting assessments with strict runtime guardrails and zero-secret frontend exposure.

## High-Level Component Architecture

```mermaid
flowchart LR
    Browser["Browser (React 18 + TS SPA)"] -->|Same-origin HTTP /api/*| Nginx["Nginx Unprivileged\n(:8080 -> host :5173)"]
    Nginx -->|Static assets & SPA fallback| Dist["Vite Production Bundle\n(/usr/share/nginx/html)"]
    Nginx -->|Reverse proxy /api/*| API["FastAPI Backend\n(Uvicorn, :8000)"]

    subgraph Backend["Backend Container (non-root appuser)"]
        API --> Routers["API Routers\nhealth, exemplars, datasets,\nexperiments, settings"]
        Routers --> Worker["ExperimentWorker\n(Bounded ThreadPool + Semaphore)"]
        Worker --> Core["Evaluation Core\nselector, leakage, guardrails,\nevaluation, plotting, normalization"]
        Core --> Providers["ModelProvider\nDeterministicMockProvider |\nOpenAIProvider (env key only)"]
        Worker --> Store["LocalArtifactStore\n(/app/artifacts)"]
    end

    API --> DB[("PostgreSQL 16\n(SQLAlchemy 2 + Alembic)")]
    Worker --> DB
    Providers -.->|Only if OPENAI_API_KEY set| OpenAI["OpenAI API"]
```

## Key Architectural Principles

1. **Same-Origin Browser Isolation:** The React SPA calls only relative `/api/*` paths ([frontend/src/api/client.ts](../frontend/src/api/client.ts)). It never embeds API base URLs or provider credentials. In development, Vite proxies `/api` to `VITE_API_URL`; in production, Nginx reverse-proxies `/api/` to `${BACKEND_URL}/api/`.
2. **Deterministic Default, Opt-In Live Provider:** By default, `DEFAULT_PROVIDER=mock` runs `DeterministicMockProvider` with lexical-hash 64-d vectors and realistic recency/plateau modeling so every test, CLI task, and CI job runs reproducibly without external network calls or secrets.
3. **Fail-Closed Leakage Prevention:** `evaluate_condition()` executes `check_leakage()` before making any provider call. Any exact or normalized-hash overlap raises `LeakageDetectedError` and fails the run cleanly with an audit report.
4. **Bounded Execution & Guardrails:** Every run enforces step limits, per-call timeouts, capped exponential backoff with seeded jitter, token budget reservations, output allowlist validation/quarantine, and trace secret redaction.
5. **Migration-First Persistence:** On container startup, [backend/entrypoint.sh](../backend/entrypoint.sh) runs `alembic upgrade head` against PostgreSQL before launching `uvicorn`, while `lifespan` in `app/main.py` idempotently seeds licence-safe demo datasets (`demo-exemplars`, `demo-test-50`) from `/data`.

## Experiment Execution Flow

```mermaid
sequenceDiagram
    actor User
    participant UI as React SPA
    participant Nginx as Nginx Proxy
    participant API as FastAPI
    participant DB as PostgreSQL 16
    participant W as ExperimentWorker
    participant G as GuardrailController
    participant P as ModelProvider

    User->>UI: Configure task, provider, seed & click Run
    UI->>Nginx: POST /api/experiments
    Nginx->>API: Proxy request
    API->>DB: Validate datasets & insert ExperimentRun (status=queued)
    API->>W: worker.submit(run_id)
    API-->>UI: 202 Accepted { id, status: "queued" }

    loop Every 1.5s while inspecting
        UI->>API: GET /api/experiments/{id} & /traces
    end

    W->>DB: Mark status=running, load exemplar/test items
    W->>G: Run leakage check (fail closed)
    loop Each condition / test item
        W->>G: consume_step() + check_and_reserve_tokens()
        W->>P: Select shots & execute_with_timeout_and_retry()
        G->>G: validate_label() & record redacted TraceEvent
    end
    W->>Store: Persist report.json (+ shot_curve.png for Task 3)
    W->>DB: Bulk insert ExperimentResult, TraceEvent, Artifact, status=completed
```

## Database Entity-Relationship Schema

Managed by SQLAlchemy 2.0 ORM ([backend/app/models.py](../backend/app/models.py)) and Alembic migration [0001_initial_schema.py](../backend/alembic/versions/0001_initial_schema.py).

```mermaid
erDiagram
    datasets ||--o{ dataset_items : contains
    experiment_runs ||--o{ experiment_results : records
    experiment_runs ||--o{ trace_events : emits
    experiment_runs ||--o{ artifacts : produces

    datasets {
        string_36 id PK
        string_120 name UK
        string_20 kind "exemplar | test"
        string_40 version UK
        text description
        datetime created_at
    }
    dataset_items {
        string_64 id PK
        string_36 dataset_id FK
        text input_text
        string_64 expected_label
        json metadata_json
        string_64 content_hash UK
        string_120 licence
        datetime created_at
    }
    experiment_runs {
        string_36 id PK
        string_40 task_type
        json config_json
        string_120 provider_identity
        json dataset_versions_json
        int seed
        string_24 status
        datetime started_at
        datetime finished_at
        json summary_json
        string_64 error_code
        text error_message
        datetime created_at
    }
    experiment_results {
        string_36 id PK
        string_36 run_id FK
        string_64 condition_label
        string_64 test_item_id
        string_64 expected_label
        string_64 predicted_label
        bool valid
        bool correct
        float latency_ms
        int prompt_tokens
        int completion_tokens
        json selected_exemplar_ids
        string_32 ordering
        string_64 error_code
    }
    trace_events {
        string_36 id PK
        string_36 run_id FK
        int sequence
        string_64 event_type
        string_64 timestamp
        float duration_ms
        json attributes_json
    }
    artifacts {
        string_36 id PK
        string_36 run_id FK
        string_120 name
        string_40 kind "report | chart"
        string_255 storage_key
        string_80 content_type
        string_64 sha256_hash
        datetime created_at
    }
```

### Indexes & Constraints
- `uq_dataset_name_version`: Unique `(name, version)` on `datasets`.
- `uq_dataset_item_hash` & `ix_dataset_items_dataset_hash`: Prevents duplicate normalized exemplars/test items within the same dataset.
- `ix_experiment_results_run`: Speeds up paginated result lookups per run.
- `ix_trace_events_run_seq`: Speeds up ordered trace timeline queries `(run_id, sequence)`.
- `ON DELETE CASCADE` on all child tables referencing `datasets` or `experiment_runs`.

## Security & Secret Hygiene Model

- **Zero Secrets in DB or UI:** `OPENAI_API_KEY` is read strictly from `os.getenv(...)` at provider instantiation time ([backend/app/config.py](../backend/app/config.py)). `GET /api/settings` exposes only boolean `openai_configured` and env var name.
- **Trace Redaction:** `TraceCollector.record()` runs `redact_secrets()` recursively, masking `sk-...` tokens, `Bearer`/`authorization`/`api_key` strings, and dictionary keys containing `key`, `secret`, `token_value`, `authorization`, or `password`.
- **Non-Root Containers:** Backend runs as UID `10001` (`appuser`); frontend runs as unprivileged `nginx` (`nginxinc/nginx-unprivileged:1.27-alpine`).
- **Path Traversal Protection:** `LocalArtifactStore.resolve_path()` validates that resolved artifact paths stay strictly inside `base_dir`.
- **Nginx Security Headers:** `X-Content-Type-Options: nosniff`, `X-Frame-Options: SAMEORIGIN`, `Referrer-Policy: strict-origin-when-cross-origin`, and restrictive `Permissions-Policy`.

## Known Design Trade-Offs & Scaling Notes

- **In-Process Background Worker:** `ExperimentWorker` uses daemon threads bounded by a `threading.Semaphore` (`MAX_CONCURRENT_RUNS=2`). For horizontal multi-replica scaling, swap it with a durable external queue (e.g., Celery, RQ, or BullMQ-style worker) backed by Redis/Postgres.
- **CORS Policy:** `CORSMiddleware` currently sets `allow_origins=["*"]` for convenient local tooling; restrict to explicit origins when exposing the backend publicly outside the Nginx reverse proxy.
- **Timeout Thread Behavior:** `concurrent.futures.ThreadPoolExecutor` enforces wall-clock timeout waiting in `fut.result(timeout=...)`. Long-blocked HTTP calls inside Python threads still run until socket timeout if the underlying provider SDK doesn't cancel immediately.
