from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.auth import (
    create_access_token,
    decode_access_token,
    hash_password,
    to_caller_context,
    verify_password,
)
from app.core.tool_dispatcher import ToolCallRequest, ToolDispatcher
from app.core.tool_registry import build_assessment_tool_registry
from app.db import Base, get_db
from app.main import app
from app.models import User
from app.services import experiment_service
from app.services.artifact_store import LocalArtifactStore
from app.services.seed import seed_default_users, seed_demo_datasets

DATA_DIR = Path(__file__).resolve().parents[2] / "data"


@pytest.fixture
def rbac_env(tmp_path, monkeypatch):
    db_path = tmp_path / "test_rbac.db"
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

    monkeypatch.setattr(experiment_service, "SessionLocal", TestingSession)
    monkeypatch.setattr(experiment_service.worker, "artifact_store", LocalArtifactStore(base_dir=tmp_path / "artifacts"))

    def _override_get_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_get_db
    with TestClient(app) as client:
        yield client, seed_ids, TestingSession
    app.dependency_overrides.clear()
    engine.dispose()


def _login(client: TestClient, username: str, password: str) -> tuple[dict[str, str], dict]:
    res = client.post("/api/auth/login", json={"username": username, "password": password})
    assert res.status_code == 200
    body = res.json()
    return {"Authorization": f"Bearer {body['access_token']}"}, body["user"]


def test_password_hashing_and_token_tamper_rejection():
    pw_hash = hash_password("StrongPass!123")
    assert pw_hash.startswith("scrypt$")
    assert verify_password("StrongPass!123", pw_hash) is True
    assert verify_password("WrongPass!123", pw_hash) is False

    token = create_access_token("u-1", "alice", "viewer", ttl_seconds=60)
    claims = decode_access_token(token)
    assert claims["sub"] == "u-1" and claims["role"] == "viewer"

    # Tampered signature must fail
    tampered = token[:-4] + "AAAA"
    with pytest.raises(ValueError, match="Invalid token signature"):
        decode_access_token(tampered)

    # Expired token must fail
    expired = create_access_token("u-1", "alice", "viewer", ttl_seconds=-10)
    with pytest.raises(ValueError, match="Token expired"):
        decode_access_token(expired)


def test_unauthenticated_requests_rejected_except_health_and_login(rbac_env):
    client, _, _ = rbac_env

    # Public health endpoint remains accessible
    assert client.get("/api/health").status_code == 200

    # Protected routes fail with 401 when no Bearer token is provided
    for path in ("/api/settings", "/api/datasets", "/api/exemplars", "/api/experiments", "/api/auth/me", "/api/auth/users"):
        assert client.get(path).status_code == 401

    # Invalid password rejected with 401
    bad_login = client.post("/api/auth/login", json={"username": "admin", "password": "wrong"})
    assert bad_login.status_code == 401

    # Bad token rejected with 401
    assert client.get("/api/auth/me", headers={"Authorization": "Bearer not.a.token"}).status_code == 401


def test_viewer_researcher_admin_permissions_and_audit_trail(rbac_env):
    client, seed_ids, _ = rbac_env
    viewer_h, viewer_user = _login(client, "viewer", "Viewer@123")
    res_h, res_user = _login(client, "researcher", "Research@123")
    admin_h, admin_user = _login(client, "admin", "Admin@123")

    assert viewer_user["role"] == "viewer"
    assert res_user["role"] == "researcher"
    assert admin_user["role"] == "admin"

    # Viewer can read, but CANNOT mutate, run experiments, manage users, or read audit logs
    assert client.get("/api/settings", headers=viewer_h).status_code == 200
    assert client.get("/api/datasets", headers=viewer_h).status_code == 200
    assert client.get("/api/exemplars", headers=viewer_h).status_code == 200
    assert client.get("/api/experiments", headers=viewer_h).status_code == 200
    assert client.get("/api/exemplars/export", headers=viewer_h).status_code == 200

    assert client.post(
        "/api/exemplars",
        headers=viewer_h,
        json={"input_text": "Viewer should be blocked here", "expected_label": "billing"},
    ).status_code == 403
    assert client.post(
        "/api/datasets",
        headers=viewer_h,
        json={"name": "blocked-ds", "kind": "test", "version": "v1"},
    ).status_code == 403
    assert client.post(
        "/api/experiments",
        headers=viewer_h,
        json={"task_type": "leakage_check", "exemplar_dataset_id": seed_ids["exemplar"], "test_dataset_id": seed_ids["test"]},
    ).status_code == 403
    assert client.get("/api/auth/users", headers=viewer_h).status_code == 403
    assert client.get("/api/auth/audit-logs", headers=viewer_h).status_code == 403

    # Researcher can mutate exemplars & run experiments, but CANNOT manage users or audit logs
    ex_ok = client.post(
        "/api/exemplars",
        headers=res_h,
        json={"input_text": "Researcher created valid billing ticket", "expected_label": "billing"},
    )
    assert ex_ok.status_code == 201
    assert client.delete(f"/api/exemplars/{ex_ok.json()['id']}", headers=res_h).status_code == 200
    assert client.get("/api/auth/users", headers=res_h).status_code == 403
    assert client.get("/api/auth/audit-logs", headers=res_h).status_code == 403

    # Admin can manage users, prevent last-admin lockout, and inspect audit logs showing denied attempts
    users_res = client.get("/api/auth/users", headers=admin_h)
    assert users_res.status_code == 200
    assert all("password_hash" not in u for u in users_res.json()["users"])

    last_admin_block = client.patch(
        f"/api/auth/users/{admin_user['id']}/role",
        headers=admin_h,
        json={"role": "viewer"},
    )
    assert last_admin_block.status_code == 409
    assert last_admin_block.json()["detail"]["code"] == "LAST_ADMIN"

    # Admin creates new user, researcher tries to cancel admin's run -> 403 NOT_OWNER
    admin_run = client.post(
        "/api/experiments",
        headers=admin_h,
        json={"task_type": "leakage_check", "exemplar_dataset_id": seed_ids["exemplar"], "test_dataset_id": seed_ids["test"]},
    )
    assert admin_run.status_code == 202
    assert client.post(f"/api/experiments/{admin_run.json()['id']}/cancel", headers=res_h).status_code == 403
    assert client.post(f"/api/experiments/{admin_run.json()['id']}/cancel", headers=admin_h).status_code == 200

    # New user lifecycle + role change + disable invalidates token
    u_new = client.post(
        "/api/auth/users",
        headers=admin_h,
        json={"username": "analyst2", "password": "Password123", "role": "viewer"},
    )
    assert u_new.status_code == 201
    new_h, _ = _login(client, "analyst2", "Password123")
    assert client.get("/api/auth/me", headers=new_h).status_code == 200
    assert client.patch(f"/api/auth/users/{u_new.json()['id']}/role", headers=admin_h, json={"is_active": False}).status_code == 200
    assert client.get("/api/auth/me", headers=new_h).status_code == 401

    # Audit log contains denied 403 entries
    audit = client.get("/api/auth/audit-logs", headers=admin_h).json()
    assert any(not entry["allowed"] and entry["status_code"] == 403 for entry in audit["logs"])


def test_rbac_user_bridges_to_tool_dispatcher(demo_exemplars, demo_test_50, mock_provider):
    reg = build_assessment_tool_registry(demo_exemplars, demo_test_50, mock_provider)
    disp = ToolDispatcher(reg)

    viewer_model = User(id="v1", username="viewer", password_hash="x", role="viewer", is_active=True)
    researcher_model = User(id="r1", username="researcher", password_hash="x", role="researcher", is_active=True)

    # Viewer can run read-only check_leakage, blocked on route_ticket
    assert disp.dispatch(ToolCallRequest("t1", "check_leakage", {}), to_caller_context(viewer_model)).ok is True
    denied = disp.dispatch(
        ToolCallRequest("t2", "route_ticket", {"ticket_id": "T-1", "label": "billing"}),
        to_caller_context(viewer_model),
    )
    assert denied.ok is False and denied.error_code == "UNAUTHORIZED_TOOL"

    # Researcher can run route_ticket
    allowed = disp.dispatch(
        ToolCallRequest("t3", "route_ticket", {"ticket_id": "T-1", "label": "billing"}),
        to_caller_context(researcher_model),
    )
    assert allowed.ok is True
