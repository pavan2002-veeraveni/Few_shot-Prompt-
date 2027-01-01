from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, Field, field_validator

from app.config import settings


class ExemplarCreate(BaseModel):
    input_text: str = Field(..., min_length=3, max_length=2000)
    expected_label: str
    metadata: dict[str, Any] = Field(default_factory=dict)
    licence: str = Field(default="CC0-1.0", min_length=2, max_length=120)

    @field_validator("input_text")
    @classmethod
    def check_input_text(cls, v: str) -> str:
        cleaned = v.strip()
        if len(cleaned) < 3:
            raise ValueError("input_text must contain at least 3 non-whitespace characters")
        return cleaned

    @field_validator("expected_label")
    @classmethod
    def check_label(cls, v: str) -> str:
        cleaned = v.strip().lower()
        if cleaned not in settings.allowed_labels:
            raise ValueError(f"Label must be one of {list(settings.allowed_labels)}")
        return cleaned


class ExemplarUpdate(BaseModel):
    input_text: str | None = Field(default=None, min_length=3, max_length=2000)
    expected_label: str | None = None
    metadata: dict[str, Any] | None = None
    licence: str | None = Field(default=None, min_length=2, max_length=120)

    @field_validator("input_text")
    @classmethod
    def check_input_text(cls, v: str | None) -> str | None:
        if v is None:
            return None
        cleaned = v.strip()
        if len(cleaned) < 3:
            raise ValueError("input_text must contain at least 3 non-whitespace characters")
        return cleaned

    @field_validator("expected_label")
    @classmethod
    def check_label(cls, v: str | None) -> str | None:
        if v is None:
            return None
        cleaned = v.strip().lower()
        if cleaned not in settings.allowed_labels:
            raise ValueError(f"Label must be one of {list(settings.allowed_labels)}")
        return cleaned


class DatasetCreate(BaseModel):
    name: str = Field(..., min_length=2, max_length=120)
    kind: Literal["exemplar", "test"]
    version: str = Field(default="v1", min_length=1, max_length=40)
    description: str = ""


class ExperimentCreate(BaseModel):
    task_type: Literal["static_vs_dynamic", "shot_curve", "order_effects", "leakage_check"]
    exemplar_dataset_id: str
    test_dataset_id: str
    provider_mode: Literal["mock", "openai"] = "mock"
    model_name: str | None = None
    k: int = Field(default=3, ge=0, le=20)
    shot_counts: list[int] = Field(default_factory=lambda: [0, 1, 3, 5, 8])
    selection_mode: Literal["static", "dynamic"] = "dynamic"
    seed: int = 42
    timeout_seconds: float = Field(default=15.0, gt=0.05, le=120.0)
    max_retries: int = Field(default=3, ge=0, le=5)
    step_limit: int = Field(default=300, ge=1, le=2000)
    token_budget: int = Field(default=120000, ge=100, le=2000000)

    @field_validator("shot_counts")
    @classmethod
    def check_shot_counts(cls, v: list[int]) -> list[int]:
        if not v:
            raise ValueError("shot_counts must not be empty")
        if any(s < 0 or s > 20 for s in v):
            raise ValueError("Each value in shot_counts must be between 0 and 20")
        if len(set(v)) != len(v):
            raise ValueError("shot_counts must not contain duplicates")
        return v


class LoginRequest(BaseModel):
    username: str = Field(..., min_length=2, max_length=80)
    password: str = Field(..., min_length=4, max_length=128)


class UserCreate(BaseModel):
    username: str = Field(..., min_length=2, max_length=80, pattern=r"^[A-Za-z0-9_.-]+$")
    password: str = Field(..., min_length=6, max_length=128)
    role: Literal["admin", "researcher", "viewer"] = "viewer"


class UserRoleUpdate(BaseModel):
    role: Literal["admin", "researcher", "viewer"] | None = None
    is_active: bool | None = None
