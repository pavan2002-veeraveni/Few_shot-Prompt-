from __future__ import annotations

import json
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.evaluation import evaluate_condition
from app.core.guardrails import (
    GuardrailConfig,
    GuardrailController,
    TraceCollector,
    TransientProviderError,
    redact_secrets,
)
from app.core.normalization import content_hash, estimate_tokens, normalize_text
from app.core.providers import DeterministicMockProvider
from app.core.selector import ExemplarSelector, apply_ordering
from app.db import Base, get_db
from app.main import app
from app.schemas import ExperimentCreate
from app.services import experiment_service
from app.services.artifact_store import LocalArtifactStore
from app.services.seed import seed_default_users, seed_demo_datasets

DATA_DIR = Path(__file__).resolve().parents[2] / "data"


@pytest.fixture
def isolated_env(tmp_path, monkeypatch):
    """Provide an isolated SQLite DB, seeded demo datasets, RBAC users, and temp artifact store."""
    db_path = tmp_path / "test_api.db"
    engine = create_engine(
        f"sqlite:///{db_path}",
        connect_args={"check_same_thread": False},
        future=True,
    )
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)
    Base.metadata.create_all(bind=engine)

    with TestingSession() as db:
        seed_default_users(db)
        seed_ids = seed_demo_datasets(db, DATA_DIR)

    # Ensure background ExperimentWorker uses the isolated DB and artifact store
    monkeypatch.setattr(experiment_service, "SessionLocal", TestingSession)
    art_store = LocalArtifactStore(base_dir=tmp_path / "artifacts")
    monkeypatch.setattr(experiment_service.worker, "artifact_store", art_store)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    def _override_get_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_get_db
    with TestClient(app) as client:
        login_res = client.post("/api/auth/login", json={"username": "admin", "password": "Admin@123"})
        assert login_res.status_code == 200
        client.headers["Authorization"] = f"Bearer {login_res.json()['access_token']}"
        yield client, seed_ids, art_store, TestingSession
    app.dependency_overrides.clear()
    engine.dispose()


def _wait_for_run(client: TestClient, run_id: str, timeout_s: float = 10.0) -> dict:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        resp = client.get(f"/api/experiments/{run_id}")
        assert resp.status_code == 200
        data = resp.json()
        if data["status"] in ("completed", "failed", "cancelled"):
            return data
        time.sleep(0.05)
    raise AssertionError(f"Run {run_id} did not finish within {timeout_s}s")


# ---------------------------------------------------------------------------
# Health & Secret-Safe Settings
# ---------------------------------------------------------------------------
def test_api_health_and_settings_hide_secrets(isolated_env, monkeypatch):
    client, _, _, _ = isolated_env

    h = client.get("/api/health")
    assert h.status_code == 200
    assert h.json() == {"status": "ok", "database": "connected"}

    # Even if OPENAI_API_KEY is set, the raw key must NEVER appear in response
    fake_secret = "sk-super-secret-value-1234567890"
    monkeypatch.setenv("OPENAI_API_KEY", fake_secret)
    s = client.get("/api/settings")
    assert s.status_code == 200
    body = s.json()
    assert body["openai_configured"] is True
    assert fake_secret not in json.dumps(body)


# ---------------------------------------------------------------------------
# Datasets & Leakage Audit
# ---------------------------------------------------------------------------
def test_api_datasets_and_leakage_audit(isolated_env):
    client, seed_ids, _, _ = isolated_env

    ds_list = client.get("/api/datasets")
    assert ds_list.status_code == 200
    datasets = ds_list.json()["datasets"]
    assert {d["name"] for d in datasets} == {"demo-exemplars", "demo-test-50"}

    # Create dataset + duplicate conflict
    r_create = client.post(
        "/api/datasets",
        json={"name": "custom-eval", "kind": "test", "version": "v2", "description": "QA set"},
    )
    assert r_create.status_code == 201
    r_dup = client.post(
        "/api/datasets",
        json={"name": "custom-eval", "kind": "test", "version": "v2"},
    )
    assert r_dup.status_code == 409
    assert r_dup.json()["detail"]["code"] == "DATASET_EXISTS"

    # Clean audit on seeded datasets
    clean = client.get(
        "/api/datasets/leakage-check",
        params={"exemplar_dataset_id": seed_ids["exemplar"], "test_dataset_id": seed_ids["test"]},
    )
    assert clean.status_code == 200
    assert clean.json()["clean"] is True
    assert clean.json()["overlap_count"] == 0

    # Regression test: nonexistent datasets must return 404, never a false-positive clean audit
    missing = client.get(
        "/api/datasets/leakage-check",
        params={"exemplar_dataset_id": "does-not-exist", "test_dataset_id": seed_ids["test"]},
    )
    assert missing.status_code == 404
    assert missing.json()["detail"]["code"] == "DATASET_NOT_FOUND"


# ---------------------------------------------------------------------------
# Exemplar CRUD, Validation, Duplicate Conflict, Import & Export
# ---------------------------------------------------------------------------
def test_api_exemplars_crud_validation_and_import_export(isolated_env):
    client, _, _, _ = isolated_env

    initial = client.get("/api/exemplars").json()
    assert initial["total"] == 24

    # Whitespace-only input must fail validation
    bad_ws = client.post(
        "/api/exemplars",
        json={"input_text": "     ", "expected_label": "billing", "licence": "CC0-1.0"},
    )
    assert bad_ws.status_code == 422

    # Disallowed label must fail validation
    bad_lbl = client.post(
        "/api/exemplars",
        json={"input_text": "Valid ticket text", "expected_label": "unknown", "licence": "CC0-1.0"},
    )
    assert bad_lbl.status_code == 422

    # Create two distinct exemplars
    r1 = client.post(
        "/api/exemplars",
        json={"input_text": "Alpha billing invoice charged twice", "expected_label": "billing", "licence": "CC0-1.0"},
    )
    r2 = client.post(
        "/api/exemplars",
        json={"input_text": "Beta technical crash on startup", "expected_label": "technical", "licence": "CC0-1.0"},
    )
    assert r1.status_code == 201 and r2.status_code == 201
    id1, id2 = r1.json()["id"], r2.json()["id"]

    # Duplicate normalized create -> 409
    dup_create = client.post(
        "/api/exemplars",
        json={"input_text": "ALPHA BILLING INVOICE CHARGED TWICE!!!", "expected_label": "billing"},
    )
    assert dup_create.status_code == 409
    assert dup_create.json()["detail"]["code"] == "DUPLICATE_EXEMPLAR"

    # Regression test: PATCH creating a duplicate hash -> 409 (not 500 IntegrityError)
    dup_patch = client.patch(
        f"/api/exemplars/{id2}",
        json={"input_text": "alpha billing invoice charged twice!"},
    )
    assert dup_patch.status_code == 409
    assert dup_patch.json()["detail"]["code"] == "DUPLICATE_EXEMPLAR"

    # PATCH validation: 1-char licence & whitespace text rejected
    assert client.patch(f"/api/exemplars/{id1}", json={"licence": "x"}).status_code == 422
    assert client.patch(f"/api/exemplars/{id1}", json={"input_text": "   "}).status_code == 422

    # Valid PATCH & DELETE
    assert client.patch(f"/api/exemplars/{id1}", json={"expected_label": "account"}).status_code == 200
    assert client.delete(f"/api/exemplars/{id1}").status_code == 200
    assert client.delete(f"/api/exemplars/{id2}").status_code == 200

    # 404 on missing items
    assert client.patch("/api/exemplars/missing-id", json={"licence": "MIT"}).status_code == 404
    assert client.delete("/api/exemplars/missing-id").status_code == 404

    # Bulk JSONL import (1 valid, 1 invalid label, 1 duplicate) + empty error
    assert client.post("/api/exemplars/import", json={"jsonl": "   "}).status_code == 400
    jsonl_payload = "\n".join([
        json.dumps({"input": "Unique shipping box arrived crushed today", "output": "shipping", "licence": "CC0-1.0"}),
        json.dumps({"input": "Bad label row", "output": "invalid_cat"}),
        json.dumps({"input": "unique shipping box arrived crushed today!", "output": "shipping"}),
    ])
    imp = client.post("/api/exemplars/import", json={"jsonl": jsonl_payload})
    assert imp.status_code == 200
    assert imp.json()["inserted"] == 1
    assert len(imp.json()["errors"]) == 2

    # Export returns valid JSONL with 25 rows
    exp = client.get("/api/exemplars/export")
    assert exp.status_code == 200
    exported_lines = [line for line in exp.text.splitlines() if line.strip()]
    assert len(exported_lines) == 25
    assert all("input" in json.loads(line) and "output" in json.loads(line) for line in exported_lines)


# ---------------------------------------------------------------------------
# Experiments API, Worker, Artifacts & Error Contracts
# ---------------------------------------------------------------------------
def test_api_experiments_end_to_end_and_error_contracts(isolated_env):
    client, seed_ids, _, _ = isolated_env

    # Regression test: nonexistent run must return 404 on all sub-resources
    for path in (
        "/api/experiments/no-such-run",
        "/api/experiments/no-such-run/results",
        "/api/experiments/no-such-run/traces",
        "/api/experiments/no-such-run/artifacts/report.json",
    ):
        assert client.get(path).status_code == 404
    assert client.post("/api/experiments/no-such-run/cancel").status_code == 404

    # OpenAI requested without env key fails fast with 400
    no_key = client.post(
        "/api/experiments",
        json={
            "task_type": "static_vs_dynamic",
            "exemplar_dataset_id": seed_ids["exemplar"],
            "test_dataset_id": seed_ids["test"],
            "provider_mode": "openai",
        },
    )
    assert no_key.status_code == 400
    assert no_key.json()["detail"]["code"] == "PROVIDER_NOT_CONFIGURED"

    # shot_curve with <50 test items rejected with 400
    small_ds = client.post("/api/datasets", json={"name": "small-test", "kind": "test", "version": "v1"}).json()
    too_small = client.post(
        "/api/experiments",
        json={
            "task_type": "shot_curve",
            "exemplar_dataset_id": seed_ids["exemplar"],
            "test_dataset_id": small_ds["id"],
        },
    )
    assert too_small.status_code == 400
    assert too_small.json()["detail"]["code"] == "INSUFFICIENT_TEST_ITEMS"

    # Invalid shot_counts rejected by Pydantic
    for bad_shots in ([], [-1, 1], [1, 1, 3], [0, 25]):
        with pytest.raises(ValidationError):
            ExperimentCreate(
                task_type="shot_curve",
                exemplar_dataset_id=seed_ids["exemplar"],
                test_dataset_id=seed_ids["test"],
                shot_counts=bad_shots,
            )

    # Full end-to-end shot_curve run -> artifacts + results + traces
    q = client.post(
        "/api/experiments",
        json={
            "task_type": "shot_curve",
            "exemplar_dataset_id": seed_ids["exemplar"],
            "test_dataset_id": seed_ids["test"],
            "provider_mode": "mock",
            "seed": 42,
        },
    )
    assert q.status_code == 202
    run_id = q.json()["id"]
    detail = _wait_for_run(client, run_id)
    assert detail["status"] == "completed"
    assert len(detail["summary"]["curve"]) == 5
    artifact_names = {a["name"] for a in detail["artifacts"]}
    assert artifact_names == {"report.json", "shot_curve.png"}

    png = client.get(f"/api/experiments/{run_id}/artifacts/shot_curve.png")
    assert png.status_code == 200
    assert png.headers["content-type"] == "image/png"
    assert png.content.startswith(b"\x89PNG\r\n\x1a\n")

    results = client.get(f"/api/experiments/{run_id}/results?limit=50&offset=0").json()
    assert results["total"] == 250
    assert len(results["results"]) == 50

    traces = client.get(f"/api/experiments/{run_id}/traces?limit=20").json()
    assert traces["total"] > 0
    assert traces["events"][0]["event_type"] == "leakage_check"

    # Contaminated run must fail closed with DATA_LEAKAGE_DETECTED AND persist trace events
    leaked_ds = client.post("/api/datasets", json={"name": "leaked-test", "kind": "test", "version": "v1"}).json()
    first_ex = client.get("/api/exemplars").json()["items"][0]
    client.post(
        f"/api/exemplars?dataset_id={leaked_ds['id']}",
        json={"input_text": first_ex["input_text"].upper() + "!!!", "expected_label": first_ex["expected_label"]},
    )
    q_leak = client.post(
        "/api/experiments",
        json={
            "task_type": "static_vs_dynamic",
            "exemplar_dataset_id": seed_ids["exemplar"],
            "test_dataset_id": leaked_ds["id"],
            "provider_mode": "mock",
        },
    )
    assert q_leak.status_code == 202
    leak_detail = _wait_for_run(client, q_leak.json()["id"])
    assert leak_detail["status"] == "failed"
    assert leak_detail["error_code"] == "DATA_LEAKAGE_DETECTED"
    leak_traces = client.get(f"/api/experiments/{q_leak.json()['id']}/traces").json()
    assert leak_traces["total"] >= 1
    assert leak_traces["events"][0]["event_type"] == "leakage_check"


# ---------------------------------------------------------------------------
# Security: Artifact Path Traversal & Trace Secret Redaction
# ---------------------------------------------------------------------------
def test_artifact_store_blocks_traversal_and_sibling_prefix(tmp_path):
    base = tmp_path / "artifacts"
    sibling = tmp_path / "artifacts_evil"
    sibling.mkdir(parents=True)
    secret_file = sibling / "secret.txt"
    secret_file.write_text("top-secret", encoding="utf-8")

    store = LocalArtifactStore(base_dir=base)
    key, digest = store.save_bytes("run-1", "report.json", b'{"ok": true}')
    assert len(digest) == 64
    assert store.resolve_path(key).read_bytes() == b'{"ok": true}'

    # Direct parent traversal and sibling prefix attack must both raise ValueError
    with pytest.raises(ValueError, match="Invalid artifact path"):
        store.resolve_path("../artifacts_evil/secret.txt")
    with pytest.raises(ValueError, match="Invalid artifact path"):
        store.resolve_path("../../etc/passwd")


def test_secret_redaction_preserves_token_counts_and_masks_auth_tokens():
    payload = {
        "prompt_tokens": 120,
        "completion_tokens": 1,
        "access_token": "tok_live_987654",
        "auth_token": "abc",
        "nested": {"api_key": "secret", "note": "Bearer sk-1234567890abcdef"},
    }
    safe = redact_secrets(payload)
    assert safe["prompt_tokens"] == 120
    assert safe["completion_tokens"] == 1
    assert safe["access_token"] == "[REDACTED]"
    assert safe["auth_token"] == "[REDACTED]"
    assert safe["nested"]["api_key"] == "[REDACTED]"
    assert "[REDACTED]" in safe["nested"]["note"]


# ---------------------------------------------------------------------------
# Guardrail & Selector Edge Cases
# ---------------------------------------------------------------------------
def test_guardrail_retry_exhaustion():
    tr = TraceCollector()
    ctrl = GuardrailController(GuardrailConfig(max_retries=1, base_backoff_seconds=0.005), tr)
    flaky = DeterministicMockProvider(fail_first_n=5)
    with pytest.raises(TransientProviderError):
        ctrl.execute_with_timeout_and_retry(
            lambda: flaky.complete([{"role": "user", "content": "billing charge"}]),
            "always_fail",
        )
    assert any(e["event_type"] == "retry_exhausted" for e in tr.events)


def test_evaluate_condition_cooperative_cancellation(demo_exemplars, demo_test_50, mock_provider):
    tr = TraceCollector()
    res = evaluate_condition(
        demo_exemplars,
        demo_test_50[:10],
        mock_provider,
        k=3,
        selection_mode="dynamic",
        ordering="original",
        seed=42,
        guardrail_config=GuardrailConfig(),
        tracer=tr,
        cancel_check=lambda: True,
    )
    assert res["summary"]["cancelled"] is True
    assert res["summary"]["terminated_reason"] == "cancelled"
    assert res["summary"]["evaluated_count"] == 0
    assert any(e["event_type"] == "run_cancelled" for e in tr.events)


def test_selector_and_normalization_edge_cases(demo_exemplars, mock_provider):
    sel = ExemplarSelector(demo_exemplars, mock_provider)
    assert sel.select("anything", k=0) == []
    with pytest.raises(ValueError, match="only contains"):
        sel.select("anything", k=999)

    subset = demo_exemplars[:4]
    assert [e.id for e in apply_ordering(subset, "reversed")] == [e.id for e in reversed(subset)]

    assert normalize_text("  Café!!  —  123 ") == "café 123"
    assert content_hash("Hello, World!") == content_hash("hello world")
    assert estimate_tokens("") == 0
    assert estimate_tokens("a") == 1
    assert estimate_tokens("a" * 40) == 10
