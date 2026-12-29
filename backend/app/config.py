from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    database_url: str = os.getenv(
        "DATABASE_URL",
        "sqlite:///./fewshot_workbench.db",
    )
    artifact_dir: Path = Path(os.getenv("ARTIFACT_DIR", "./artifacts"))
    default_provider: str = os.getenv("DEFAULT_PROVIDER", "mock")
    openai_model: str = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
    openai_embedding_model: str = os.getenv(
        "OPENAI_EMBEDDING_MODEL", "text-embedding-3-small"
    )
    # Secrets are read ONLY from environment variables, never stored in DB or exposed to UI.
    openai_api_key_env_name: str = "OPENAI_API_KEY"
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
