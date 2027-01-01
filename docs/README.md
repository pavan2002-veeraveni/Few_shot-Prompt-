# FewShotLab Documentation

Welcome to the engineering documentation for **FewShotLab** — the Topic 8 Few-Shot Prompting Assessment Workbench.

## Documentation Map

| Document | Purpose |
| --- | --- |
| [PROJECT_DOCUMENT.md](./PROJECT_DOCUMENT.md) | Complete assessor-ready project report from planning through implementation, testing, results, and submission checklist |
| [architecture.md](./architecture.md) | High-level system design, Mermaid diagrams (component, sequence, ER), security model, and architectural trade-offs |
| [codebase.md](./codebase.md) | Complete annotated repository layout covering backend, frontend, datasets, Docker, and CI/CD |
| [implementation.md](./implementation.md) | Deep-dive into core algorithms (Tasks 1–5), runtime guardrails, providers, worker, frontend CSS system, and CLI |
| [api-reference.md](./api-reference.md) | Exhaustive REST API contract for every `/api/*` endpoint with parameters, payloads, and status/error codes |
| [testing.md](./testing.md) | Automated `pytest` inventory (31 tests, 91% coverage), CLI verification tasks, frontend build checks, and live smoke tests |
| [video_demonstration.md](./video_demonstration.md) | Complete 8–10 minute video recording script, narration, commands, and submission checklist (recording pending) |
| [deployment.md](./deployment.md) | Production Dockerfiles, Compose topology, Nginx proxy, Alembic migrations, environment variables, and CI/CD pipeline |

## Quick Start

### Option 1: Docker Compose (Recommended)

```powershell
# Copy env template (never commit .env)
Copy-Item .env.example .env

# Build and start db + backend + frontend
docker compose up -d --build --wait
```

If default ports (`5432`, `8000`, `5173`) are occupied on your host, override them before starting:

```powershell
$env:POSTGRES_PORT="5434"
$env:BACKEND_PORT="8002"
$env:FRONTEND_PORT="5176"
docker compose up -d --build --wait
```

- **Frontend UI:** `http://localhost:5173` (or your `FRONTEND_PORT`)
- **Backend API & Swagger Docs:** `http://localhost:8000/docs` (or your `BACKEND_PORT`)
- **Health Check:** `GET /api/health`

### Option 2: Local Development

```powershell
# Backend (Python 3.11+ / venv)
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\pytest.exe -v
.\.venv\Scripts\uvicorn.exe app.main:app --reload --port 8000

# Frontend (Node 20+)
cd ..\frontend
npm ci
npm run dev
```

## Core Capabilities Covered

- **Task 1 — Exemplar Bank:** Curated CRUD + JSONL import/export with NFKC normalization, SHA-256 deduplication, label validation, and licence metadata (`CC0-1.0`).
- **Task 2 — Static vs. Dynamic Selection:** Fixed bank prefix vs. cosine similarity nearest-neighbor selection per query.
- **Task 3 — Shot Curve:** `0 / 1 / 3 / 5 / 8` shot evaluation across a strict minimum of 50 held-out test items with rendered Matplotlib PNG plot (`shot_curve.png`).
- **Task 4 — Order Effects:** `original`, `reversed`, and deterministically `shuffled` exemplar ordering comparison with seed reproducibility.
- **Task 5 — Leakage Audit:** Fail-closed exact-string and normalized-hash overlap detection between exemplar bank and held-out test set.
- **Six Runtime Guardrails:** Hard step limit, per-call timeout, capped exponential backoff retry with jitter, token budget enforcement, strict output validation/quarantine, and recursive secret redaction in traces.
- **Topic 1 Stretch Task:** Goal-driven agent routing loop demonstrating how dynamic few-shot exemplars alter tool-routing actions.
