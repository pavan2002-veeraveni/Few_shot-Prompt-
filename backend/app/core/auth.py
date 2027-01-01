from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from typing import Any, Callable, Literal

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.config import settings
from app.core.tool_dispatcher import CallerContext
from app.db import get_db
from app.models import AuditLog, User

UserRole = Literal["admin", "researcher", "viewer"]
ALLOWED_ROLES: tuple[str, ...] = ("admin", "researcher", "viewer")

# Centralized Role -> Permissions mapping (shared by API routes & ToolDispatcher)
ROLE_PERMISSIONS: dict[str, frozenset[str]] = {
    "admin": frozenset(
        {
            "users:manage",
            "audit:read",
            "settings:read",
            "datasets:read",
            "datasets:write",
            "exemplars:read",
            "exemplars:write",
            "experiments:read",
            "experiments:run",
            "experiments:cancel",
            "tickets:route",
        }
    ),
    "researcher": frozenset(
        {
            "settings:read",
            "datasets:read",
            "datasets:write",
            "exemplars:read",
            "exemplars:write",
            "experiments:read",
            "experiments:run",
            "experiments:cancel",
            "tickets:route",
        }
    ),
    "viewer": frozenset(
        {
            "settings:read",
            "datasets:read",
            "exemplars:read",
            "experiments:read",
        }
    ),
}

# Process-level fallback signing secret when AUTH_SECRET_KEY is not set in env (dev/demo only).
_EPHEMERAL_SECRET = secrets.token_urlsafe(32)
_bearer = HTTPBearer(auto_error=False)


def _signing_key() -> bytes:
    configured = settings.auth_secret_key
    return (configured or _EPHEMERAL_SECRET).encode("utf-8")


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(data: str) -> bytes:
    padding = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode((data + padding).encode("ascii"))


# ---------------------------------------------------------------------------
# Password hashing (Python stdlib scrypt + constant-time verify; zero extra deps)
# ---------------------------------------------------------------------------
def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt.encode("utf-8"),
        n=2**14,
        r=8,
        p=1,
        dklen=32,
    ).hex()
    return f"scrypt${salt}${digest}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        scheme, salt, expected_hex = stored_hash.split("$", 2)
    except ValueError:
        return False
    if scheme != "scrypt":
        return False
    derived = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt.encode("utf-8"),
        n=2**14,
        r=8,
        p=1,
        dklen=32,
    ).hex()
    return hmac.compare_digest(derived, expected_hex)


# ---------------------------------------------------------------------------
# Stateless HMAC-SHA256 access tokens (JWT-compatible 3-part format)
# ---------------------------------------------------------------------------
def create_access_token(
    user_id: str,
    username: str,
    role: str,
    ttl_seconds: int | None = None,
) -> str:
    now = int(time.time())
    ttl = ttl_seconds if ttl_seconds is not None else settings.auth_token_ttl_seconds
    header = _b64url_encode(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode("utf-8"))
    payload = _b64url_encode(
        json.dumps(
            {"sub": user_id, "username": username, "role": role, "iat": now, "exp": now + ttl},
            separators=(",", ":"),
        ).encode("utf-8")
    )
    signing_input = f"{header}.{payload}".encode("ascii")
    sig = _b64url_encode(hmac.new(_signing_key(), signing_input, hashlib.sha256).digest())
    return f"{header}.{payload}.{sig}"


def decode_access_token(token: str) -> dict[str, Any]:
    parts = token.split(".")
    if len(parts) != 3:
        raise ValueError("Malformed token format")
    header_b64, payload_b64, sig_b64 = parts
    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    expected_sig = _b64url_encode(hmac.new(_signing_key(), signing_input, hashlib.sha256).digest())
    if not hmac.compare_digest(sig_b64, expected_sig):
        raise ValueError("Invalid token signature")
    payload = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
    if int(payload.get("exp", 0)) < int(time.time()):
        raise ValueError("Token expired")
    return payload


def permissions_for_role(role: str) -> frozenset[str]:
    return ROLE_PERMISSIONS.get(role, frozenset())


def has_permission(role: str, permission: str) -> bool:
    return permission in permissions_for_role(role)


def to_caller_context(user: User, correlation_id: str | None = None) -> CallerContext:
    kwargs: dict[str, Any] = {
        "actor": user.username,
        "roles": frozenset({user.role}),
        "permissions": permissions_for_role(user.role),
    }
    if correlation_id:
        kwargs["correlation_id"] = correlation_id
    return CallerContext(**kwargs)


def serialize_user(user: User) -> dict[str, Any]:
    return {
        "id": user.id,
        "username": user.username,
        "role": user.role,
        "is_active": user.is_active,
        "permissions": sorted(permissions_for_role(user.role)),
        "created_at": user.created_at.isoformat() if user.created_at else None,
    }


def record_audit_event(
    db: Session,
    actor_username: str,
    actor_role: str,
    action: str,
    resource: str,
    allowed: bool,
    status_code: int,
) -> None:
    try:
        db.add(
            AuditLog(
                actor_username=actor_username,
                actor_role=actor_role,
                action=action,
                resource=resource,
                allowed=allowed,
                status_code=status_code,
            )
        )
        db.commit()
    except Exception:
        db.rollback()


# ---------------------------------------------------------------------------
# FastAPI dependencies
# ---------------------------------------------------------------------------
def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: Session = Depends(get_db),
) -> User:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=401,
            detail={"code": "UNAUTHENTICATED", "message": "Valid Bearer access token required."},
        )
    try:
        payload = decode_access_token(credentials.credentials)
    except ValueError as exc:
        raise HTTPException(
            status_code=401,
            detail={"code": "INVALID_TOKEN", "message": str(exc)},
        )
    user = db.get(User, payload.get("sub"))
    if not user or not user.is_active:
        raise HTTPException(
            status_code=401,
            detail={"code": "USER_INACTIVE", "message": "Account not found or deactivated."},
        )
    return user


def require_permission(permission: str) -> Callable[..., User]:
    def _checker(
        request: Request,
        user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> User:
        if not has_permission(user.role, permission):
            record_audit_event(
                db,
                actor_username=user.username,
                actor_role=user.role,
                action=permission,
                resource=f"{request.method} {request.url.path}",
                allowed=False,
                status_code=403,
            )
            raise HTTPException(
                status_code=403,
                detail={
                    "code": "FORBIDDEN",
                    "message": f"Role '{user.role}' lacks required permission '{permission}'.",
                },
            )
        return user

    return _checker
