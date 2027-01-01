# Video Demonstration Script & Recording Guide

> **Status: Prepared Documentation — Actual Video Recording & Upload PENDING**  
> No video file or Loom/YouTube link exists in the repository yet. Do **not** mark the video submission requirement complete until you record, upload, verify public/assessor accessibility, and paste the verified link into `README.md`.

## Recommended Format & Duration
- **Duration:** `8–10 minutes` (the Topic 8 brief does not prescribe an exact length; 8–10 minutes covers every core task, guardrail, test, CI/CD, and live deployment without rushing).
- **Resolution:** `1080p` (`1920x1080`), clear microphone audio, terminal font size `14–16pt`.
- **Platform:** Loom or YouTube (Unlisted or Public — **verify in an incognito browser** before submitting).

## Pre-Recording Setup Checklist
1. Open the repository in VS Code at `fewshot-assessment-workbench/`.
2. Have two browser tabs ready:
   - Live app: `https://fewshot-assessment-workbench.vercel.app` (or local Docker `http://localhost:5173`)
   - GitHub repo & Actions tab: `https://github.com/pavan2002-veeraveni/few--shot-prompting-/actions`
3. Have a PowerShell terminal opened inside `fewshot-assessment-workbench/backend/` with `.venv` ready.
4. Confirm **no secrets, tokens, or personal data** appear on screen or in `.env` files before recording.

---

## Step-by-Step Recording Sequence & Narration

### Segment 1 — Introduction, Objectives & Project Structure (`0:00–1:15`)
- **Screen:** VS Code Explorer (`fewshot-assessment-workbench/`) + `README.md`.
- **Narration:**
  > "This is **FewShotLab**, my Topic 8 Few-Shot Prompting Assessment Workbench. It solves five core practical tasks—exemplar bank curation, static vs. dynamic selection, a 0/1/3/5/8 shot curve on 50 held-out items, exemplar order effects, and fail-closed train/test leakage detection—alongside six runtime guardrails, a Topic 1 agent-loop stretch task with a strict tool registry, dispatcher, and parallel executor, full test coverage, Docker, GitHub Actions CI/CD, and live Vercel deployment."
- **Highlight folders:** `backend/app/core/`, `backend/app/api/`, `backend/tests/`, `data/`, `traces/`, `evidence/`, `frontend/src/`, `docs/`, `.github/workflows/ci-cd.yml`.

### Segment 2 — Architecture, Design Decisions & Auth/RBAC Rationale (`1:15–2:30`)
- **Screen:** Open `docs/architecture.md` (Mermaid diagrams) + `backend/app/config.py`.
- **Narration:** Explain:
  - Decoupled `app/core/` engine reused identically by CLI, `pytest`, FastAPI worker, Docker, and Vercel Services.
  - Same-origin `/api/*` proxy pattern (Vite in dev, Nginx in Docker, Vercel Services in prod).
  - Deterministic mock provider (`is_mock: true`) for credential-free reproducibility; opt-in `OpenAIProvider` reading `OPENAI_API_KEY` solely from environment variables.
  - **Authentication/RBAC decision:** User auth/RBAC is outside the Topic 8 assessment requirements; however, **tool-level permission checks** (`required_permissions` in `ToolRegistry` / `ToolDispatcher`) are implemented and tested so unauthorized tool calls fail with `UNAUTHORIZED_TOOL`.

### Segment 3 — Tasks 1–5 & Live UI / API Walkthrough (`2:30–4:30`)
- **Screen:** Browser on `https://fewshot-assessment-workbench.vercel.app`.
  1. **Overview tab:** Show healthy backend/DB, 2 datasets loaded (`24` + `50`), Mock Mode badge.
  2. **Exemplar Bank (Task 1):** Show color-coded `CC0-1.0` items, add a test exemplar, show duplicate rejection (`409`), delete the test item.
  3. **Datasets & Leakage (Task 5):** Click **Run Train/Test Leakage Audit** → green banner (`Clean · 0 Overlaps`).
  4. **Experiments (Tasks 2–4):**
     - Run **Task 2: Static vs Dynamic** → show Results accuracy delta (`+0.58` on full 24-item bank).
     - Run **Task 3: Shot Curve** → show `shot_curve.png` inline preview and downloadable `report.json`.
     - Run **Task 4: Order Effects** → show `original`, `reversed`, `shuffled` comparison and seed determinism.
  5. **Settings tab:** Show safe non-secret limits and `openai_configured: false`.
- **Optional Terminal API Commands:**
  ```powershell
  $base = "https://fewshot-assessment-workbench.vercel.app"
  Invoke-RestMethod "$base/api/health"
  Invoke-RestMethod "$base/api/datasets"
  Invoke-RestMethod "$base/api/settings"
  ```

### Segment 4 — Guardrails, Strict Tool Dispatch & Parallel Execution (`4:30–6:15`)
- **Screen:** VS Code showing `tool_registry.py`, `tool_dispatcher.py`, `parallel_executor.py`, and `traces/`.
- **Commands:**
  ```powershell
  .\.venv\Scripts\python.exe cli.py guardrails
  .\.venv\Scripts\python.exe cli.py stretch
  .\.venv\Scripts\python.exe cli.py tool_agent
  ```
- **Highlight:**
  - Show `traces/02_guardrails_trace.json`: `STEP_LIMIT_EXCEEDED`, `CALL_TIMEOUT`, retry recovery (`2` retries with backoff), `TOKEN_BUDGET_EXCEEDED`, `INVALID_MODEL_OUTPUT` quarantine.
  - Show `traces/04_tool_dispatch_parallel_trace.json`: `check_leakage` + `select_exemplars` running concurrently (`parallel_batch_completed` with `speedup_factor`), matching `assistant.tool_calls` ↔ `role: "tool"` messages, `route_ticket` running sequentially with idempotency key.
  - Explain strict rejection of unknown tools (`UNKNOWN_TOOL`), malformed JSON (`MALFORMED_ARGUMENTS`), extra/missing args (`INVALID_ARGUMENTS`), unauthorized callers (`UNAUTHORIZED_TOOL`), and traceback-safe errors.

### Segment 5 — Dependency Pinning, Tests & Coverage Report (`6:15–7:45`)
- **Screen:** `backend/requirements.txt`, `backend/requirements-dev.txt`, `frontend/package-lock.json`, terminal.
- **Commands:**
  ```powershell
  .\.venv\Scripts\pytest.exe -v --cov=app --cov-report=term-missing
  .\.venv\Scripts\python.exe -m pip_audit -r requirements.txt
  cd ..\frontend; npm audit --omit=dev
  ```
- **Show expected verified outputs:**
  - `31 passed`, `91%` total coverage (`guardrails.py`, `datasets.py`, `artifact_store.py`, `models.py` at `100%`).
  - `npm audit --omit=dev`: `found 0 vulnerabilities` (note dev-only Vite/esbuild advisory requiring major v8 bump).

### Segment 6 — GitHub Actions CI/CD, Docker & Vercel (`7:45–8:45`)
- **Screen:** GitHub Actions pipeline run (all 5 jobs green) + `docker-compose.yml` + Vercel deployment.
- **Highlight:** Secret hygiene check, PostgreSQL 16 service container with Alembic `upgrade -> downgrade -> upgrade`, full pytest + coverage, frontend `npm ci` + `tsc` + Vite build, Docker Buildx + GHCR + Compose smoke test + Trivy SARIF scan, live Vercel URL.

### Segment 7 — Limitations, Trade-offs & Conclusion (`8:45–9:30`)
- **Narration:** Candidly state:
  - Live OpenAI metrics require setting `OPENAI_API_KEY` (verified locally and on cloud using deterministic mock provider).
  - Vercel uses ephemeral `/tmp` SQLite until Neon Postgres `DATABASE_URL` is connected.
  - Dev-only `esbuild`/`vite` advisory requires a major Vite v8 upgrade (kept pinned to avoid breaking changes).
  - In-process daemon worker is sufficient for single-instance deployment; external queue recommended for multi-replica scale.
  - Show `docs/PROJECT_DOCUMENT.md` requirement traceability matrix and close.

---

## Post-Recording Verification Checklist
- [ ] Video recorded showing actual terminal commands, live UI, traces, tests, and CI/CD (no slides-only walkthrough).
- [ ] No API keys, tokens, personal emails, or `.env` contents visible anywhere in frames.
- [ ] Video uploaded to Loom or YouTube (Unlisted/Public).
- [ ] Link opened in an **incognito/private window** to confirm no login wall or broken permissions.
- [ ] Video URL added to `README.md` and `docs/PROJECT_DOCUMENT.md` submission checklist.
