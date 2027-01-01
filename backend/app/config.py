from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _default_database_url() -> str:
    raw = os.getenv("DATABASE_URL") or os.getenv("POSTGRES_URL")
    if raw:
        if raw.startswith("postgres://"):
            return raw.replace("postgres://", "postgresql+psycopg2://", 1)
        if raw.startswith("postgresql://"):
            return raw.replace("postgresql://", "postgresql+psycopg2://", 1)
        return raw
    if os.getenv("VERCEL"):
        return "sqlite:////tmp/fewshot_workbench.db"
    return "sqlite:///./fewshot_workbench.db"


def _default_artifact_dir() -> Path:
    raw = os.getenv("ARTIFACT_DIR")
    if raw:
        return Path(raw)
    if os.getenv("VERCEL"):
        return Path("/tmp/artifacts")
    return Path("./artifacts")


@dataclass(frozen=True)
class Settings:
    database_url: str = _default_database_url()
    artifact_dir: Path = _default_artifact_dir()
    sync_execution: bool = (
        os.getenv("SYNC_EXECUTION", "").lower() in ("1", "true", "yes")
        or bool(os.getenv("VERCEL"))
    )
    default_provider: str = os.getenv("DEFAULT_PROVIDER", "mock")
    openai_model: str = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
    openai_embedding_model: str = os.getenv(
        "OPENAI_EMBEDDING_MODEL", "text-embedding-3-small"
    )
    # Secrets are read ONLY from environment variables, never stored in DB or exposed to UI.
    openai_api_key_env_name: str = "OPENAI_API_KEY"
    auth_secret_key: str | None = os.getenv("AUTH_SECRET_KEY") or None
    auth_token_ttl_seconds: int = int(os.getenv("AUTH_TOKEN_TTL_SECONDS", "28800"))
    # Default runtime guardrails
    default_timeout_seconds: float = float(os.getenv("DEFAULT_TIMEOUT_SECONDS", "15.0"))
    default_max_retries: int = int(os.getenv("DEFAULT_MAX_RETRIES", "3"))
    default_step_limit: int = int(os.getenv("DEFAULT_STEP_LIMIT", "300"))
    default_token_budget: int = int(os.getenv("DEFAULT_TOKEN_BUDGET", "120000"))
    max_concurrent_runs: int = int(os.getenv("MAX_CONCURRENT_RUNS", "2"))
    allowed_labels: tuple[str, ...] = ("billing", "technical", "account", "shipping")

    @property
    def openai_configured(self) -> bool:
        return bool(os.getenv(self.openai_api_key_env_name, "").strip())

    def get_openai_api_key(self) -> str | None:
        val = os.getenv(self.openai_api_key_env_name, "").strip()
        return val or None


settings = Settings()
