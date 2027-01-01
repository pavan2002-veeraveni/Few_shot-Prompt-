from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.core.auth import (
    ROLE_PERMISSIONS,
    create_access_token,
    get_current_user,
    record_audit_event,
    require_permission,
    serialize_user,
    verify_password,
    hash_password,
)
from app.db import get_db
from app.models import AuditLog, User
from app.schemas import LoginRequest, UserCreate, UserRoleUpdate

router = APIRouter(prefix="/api/auth", tags=["auth-rbac"])


@router.post("/login")
def login(payload: LoginRequest, db: Session = Depends(get_db)):
    user = db.query(User).filter_by(username=payload.username.strip()).first()
    if not user or not user.is_active or not verify_password(payload.password, user.password_hash):
        record_audit_event(
            db,
            actor_username=payload.username.strip()[:80],
            actor_role="anonymous",
            action="auth:login",
            resource="POST /api/auth/login",
            allowed=False,
            status_code=401,
        )
        raise HTTPException(
            status_code=401,
            detail={"code": "INVALID_CREDENTIALS", "message": "Invalid username or password."},
        )
    token = create_access_token(user_id=user.id, username=user.username, role=user.role)
    record_audit_event(
        db,
        actor_username=user.username,
        actor_role=user.role,
        action="auth:login",
        resource="POST /api/auth/login",
        allowed=True,
        status_code=200,
    )
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": serialize_user(user),
    }


@router.get("/me")
def get_me(user: User = Depends(get_current_user)):
    return serialize_user(user)


@router.get("/roles")
def list_roles(_: User = Depends(get_current_user)):
    return {
        "roles": {role: sorted(perms) for role, perms in ROLE_PERMISSIONS.items()},
    }


@router.get("/users")
def list_users(
    _: User = Depends(require_permission("users:manage")),
    db: Session = Depends(get_db),
):
    users = db.query(User).order_by(User.created_at.asc()).all()
    return {"users": [serialize_user(u) for u in users]}


@router.post("/users", status_code=201)
def create_user(
    payload: UserCreate,
    actor: User = Depends(require_permission("users:manage")),
    db: Session = Depends(get_db),
):
    username = payload.username.strip()
    if db.query(User).filter_by(username=username).first():
        raise HTTPException(
            status_code=409,
            detail={"code": "USER_EXISTS", "message": "Username already exists."},
        )
    new_user = User(
        username=username,
        password_hash=hash_password(payload.password),
        role=payload.role,
        is_active=True,
    )
    db.add(new_user)
    db.commit()
    db.refresh(new_user)
    record_audit_event(
        db,
        actor_username=actor.username,
        actor_role=actor.role,
        action="users:create",
        resource=f"user:{new_user.username}:{new_user.role}",
        allowed=True,
        status_code=201,
    )
    return serialize_user(new_user)


@router.patch("/users/{user_id}/role")
def update_user_role(
    user_id: str,
    payload: UserRoleUpdate,
    actor: User = Depends(require_permission("users:manage")),
    db: Session = Depends(get_db),
):
    target = db.get(User, user_id)
    if not target:
        raise HTTPException(status_code=404, detail={"code": "USER_NOT_FOUND", "message": "User not found."})

    next_role = payload.role if payload.role is not None else target.role
    next_active = payload.is_active if payload.is_active is not None else target.is_active

    # Prevent locking out the system by demoting/deactivating the last active admin
    if target.role == "admin" and target.is_active and (next_role != "admin" or not next_active):
        other_admins = (
            db.query(User)
            .filter(User.role == "admin", User.is_active.is_(True), User.id != target.id)
            .count()
        )
        if other_admins == 0:
            raise HTTPException(
                status_code=409,
                detail={"code": "LAST_ADMIN", "message": "Cannot demote or deactivate the last active admin."},
            )

    target.role = next_role
    target.is_active = next_active
    db.commit()
    db.refresh(target)
    record_audit_event(
        db,
        actor_username=actor.username,
        actor_role=actor.role,
        action="users:update_role",
        resource=f"user:{target.username}:{target.role}:active={target.is_active}",
        allowed=True,
        status_code=200,
    )
    return serialize_user(target)


@router.get("/audit-logs")
def list_audit_logs(
    limit: int = Query(default=50, ge=1, le=200),
    _: User = Depends(require_permission("audit:read")),
    db: Session = Depends(get_db),
):
    logs = db.query(AuditLog).order_by(AuditLog.created_at.desc()).limit(limit).all()
    return {
        "total": len(logs),
        "logs": [
            {
                "id": l.id,
                "actor_username": l.actor_username,
                "actor_role": l.actor_role,
                "action": l.action,
                "resource": l.resource,
                "allowed": l.allowed,
                "status_code": l.status_code,
                "created_at": l.created_at.isoformat() if l.created_at else None,
            }
            for l in logs
        ],
    }
