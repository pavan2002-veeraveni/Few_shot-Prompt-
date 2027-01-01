from __future__ import annotations

from fastapi import APIRouter, Depends

from app.config import settings
from app.core.auth import require_permission
from app.models import User

router = APIRouter(prefix="/api/settings", tags=["settings"])


@router.get("")
def get_safe_settings(_: User = Depends(require_permission("settings:read"))):
    """Return safe runtime configuration only; never expose secret values."""
    return {
        "default_provider": settings.default_provider,
        "openai_configured": settings.openai_configured,
        "openai_api_key_env_name": settings.openai_api_key_env_name,
        "openai_model": settings.openai_model,
        "openai_embedding_model": settings.openai_embedding_model,
        "limits": {
            "timeout_seconds": settings.default_timeout_seconds,
            "max_retries": settings.default_max_retries,
            "step_limit": settings.default_step_limit,
            "token_budget": settings.default_token_budget,
            "max_concurrent_runs": settings.max_concurrent_runs,
        },
        "allowed_labels": list(settings.allowed_labels),
    }
