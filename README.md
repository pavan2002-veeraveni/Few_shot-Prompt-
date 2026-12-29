# FewShotLab — Topic 8 Few-Shot Prompting Assessment Workbench

Full-stack, runnable assessment platform implementing all five Topic 8 Few-Shot Prompting tasks, all six required runtime guardrails, structured tracing, and the Topic 1 agent-loop stretch task.

## Architecture

- **Frontend (`frontend/`):** React + TypeScript + Vite responsive UI communicating strictly with `/api/*`. Never holds provider keys or calls model providers directly.
- **Backend (`backend/`):** Python 3.10+ FastAPI + Pydantic + SQLAlchemy 2.0 + Alembic migrations. Evaluation logic lives in `app/core/` (`evaluation.py`, `selector.py`, `leakage.py`, `guardrails.py`, `providers.py`, `plotting.py`, `agent_stretch.py`).
- **Database:** PostgreSQL via `docker-compose.yml` (with SQLite fallback for zero-dependency local CLI/pytest runs).
- **Providers:** Deterministic credential-free mock provider (`DeterministicMockProvider`) by default; real `OpenAIProvider` enabled explicitly via `OPENAI_API_KEY` environment variable only.

## Quick Start (Docker Compose)

```bash
cp .env.example .env
docker compose up --build
```
- Frontend: `http://localhost:5173`
- Backend API Docs: `http://localhost:8000/docs`

## Local CLI & Verification Commands

```bash
cd backend
pip install -r requirements.txt

# Run all automated tests (Tasks 1-5 success/failure, guardrails, API, stretch task)
pytest -v

# Run individual assessment tasks (saves artifacts in ../evidence/)
python cli.py task1      # Exemplar bank validation
python cli.py task2      # Static vs dynamic comparison
python cli.py task3      # 0/1/3/5/8 shot curve on 50 held-out items + PNG plot
python cli.py task4      # Original vs reversed vs seeded-shuffled order effects
python cli.py task5      # Exact & normalized-hash leakage check
python cli.py guardrails # Step limit, timeout, retry, token budget, validation quarantine
python cli.py stretch    # Topic 1 agent loop wired with dynamic few-shot prompting
```

## Environment Variables (Names Only)

- `DATABASE_URL`
- `DEFAULT_PROVIDER` (`mock` or `openai`)
- `OPENAI_API_KEY` (required only when `provider_mode=openai`)
- `OPENAI_MODEL`
- `OPENAI_EMBEDDING_MODEL`
- `DEFAULT_TIMEOUT_SECONDS`, `DEFAULT_MAX_RETRIES`, `DEFAULT_STEP_LIMIT`, `DEFAULT_TOKEN_BUDGET`

## Evidence Artifacts

Pre-verified outputs from real local execution are stored in `evidence/`:
- `pytest_output.txt`
- `task1_exemplar_bank.json`
- `task2_static_vs_dynamic.json`
- `task3_shot_curve.json` & `task3_shot_curve.png`
- `task4_order_effects.json`
- `task5_leakage_check.json`
- `guardrails_evidence.json`
- `stretch_agent_trace.json`
- `secret_hygiene_check.txt`
