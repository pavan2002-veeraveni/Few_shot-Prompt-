from __future__ import annotations

import concurrent.futures
import random
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, TypeVar

T = TypeVar("T")

SECRET_PATTERNS = [
    re.compile(r"sk-[A-Za-z0-9_\-]{10,}"),
    re.compile(r"(?i)(authorization|api[_-]?key|bearer)\s*[:=]\s*\S+"),
]


def redact_secrets(value: Any) -> Any:
    """Recursively redact secret-like tokens from trace attributes."""
    if isinstance(value, str):
        redacted = value
        for pat in SECRET_PATTERNS:
            redacted = pat.sub("[REDACTED]", redacted)
        return redacted
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for k, v in value.items():
            if any(
                s in k.lower()
                for s in (
                    "key",
                    "secret",
                    "token_value",
                    "access_token",
                    "auth_token",
                    "authorization",
                    "password",
                )
            ):
                out[k] = "[REDACTED]"
            else:
                out[k] = redact_secrets(v)
        return out
    if isinstance(value, list):
        return [redact_secrets(v) for v in value]
    return value


class GuardrailError(Exception):
    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}


class StepLimitExceededError(GuardrailError):
    def __init__(self, limit: int, current: int):
        super().__init__(
            "STEP_LIMIT_EXCEEDED",
            f"Hard step limit reached ({current}/{limit}). Halting run safely.",
            {"step_limit": limit, "steps_executed": current},
        )


class CallTimeoutError(GuardrailError):
    def __init__(self, timeout_s: float):
        super().__init__(
            "CALL_TIMEOUT",
            f"Provider call exceeded per-call timeout of {timeout_s:.2f}s.",
            {"timeout_seconds": timeout_s},
        )


class TransientProviderError(GuardrailError):
    def __init__(self, message: str = "Transient upstream error"):
        super().__init__("TRANSIENT_PROVIDER_ERROR", message)


class TokenBudgetExceededError(GuardrailError):
    def __init__(self, requested: int, remaining: int, total_budget: int):
        super().__init__(
            "TOKEN_BUDGET_EXCEEDED",
            f"Request requires {requested} tokens, exceeding remaining budget ({remaining}/{total_budget}).",
            {
                "requested_tokens": requested,
                "remaining_tokens": remaining,
                "total_budget": total_budget,
            },
        )


class OutputValidationError(GuardrailError):
    def __init__(self, raw_output: str, allowed_labels: tuple[str, ...]):
        super().__init__(
            "INVALID_MODEL_OUTPUT",
            f"Quarantined unvalidated model output: {raw_output!r} not in {list(allowed_labels)}",
            {"raw_output": raw_output[:200], "allowed_labels": list(allowed_labels)},
        )


@dataclass
class TraceCollector:
    events: list[dict[str, Any]] = field(default_factory=list)

    def record(
        self,
        event_type: str,
        attributes: dict[str, Any] | None = None,
        duration_ms: float | None = None,
    ) -> dict[str, Any]:
        evt = {
            "sequence": len(self.events) + 1,
            "event_type": event_type,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "duration_ms": round(duration_ms, 3) if duration_ms is not None else None,
            "attributes": redact_secrets(attributes or {}),
        }
        self.events.append(evt)
        return evt


@dataclass
class GuardrailConfig:
    step_limit: int = 300
    timeout_seconds: float = 15.0
    max_retries: int = 3
    base_backoff_seconds: float = 0.05
    max_backoff_seconds: float = 1.0
    token_budget: int = 120000
    allowed_labels: tuple[str, ...] = ("billing", "technical", "account", "shipping")
    jitter_seed: int = 42


class GuardrailController:
    """Enforces step cap, token budget, timeout, capped exponential retry, and output validation."""

    def __init__(self, config: GuardrailConfig, tracer: TraceCollector):
        self.config = config
        self.tracer = tracer
        self.steps_used = 0
        self.tokens_used = 0
        self._rng = random.Random(config.jitter_seed)

    def consume_step(self, label: str = "eval_step") -> None:
        if self.steps_used >= self.config.step_limit:
            self.tracer.record(
                "step_limit_reached",
                {"step_limit": self.config.step_limit, "steps_used": self.steps_used, "label": label},
            )
            raise StepLimitExceededError(self.config.step_limit, self.steps_used)
        self.steps_used += 1

    def check_and_reserve_tokens(self, estimated_tokens: int) -> None:
        remaining = self.config.token_budget - self.tokens_used
        if estimated_tokens > remaining:
            self.tracer.record(
                "budget_rejected",
                {
                    "requested_tokens": estimated_tokens,
                    "remaining_tokens": remaining,
                    "token_budget": self.config.token_budget,
                },
            )
            raise TokenBudgetExceededError(estimated_tokens, remaining, self.config.token_budget)
        self.tokens_used += estimated_tokens
        self.tracer.record(
            "budget_reserved",
            {
                "reserved_tokens": estimated_tokens,
                "tokens_used": self.tokens_used,
                "token_budget": self.config.token_budget,
            },
        )

    def execute_with_timeout_and_retry(
        self,
        fn: Callable[[], T],
        operation_name: str,
    ) -> tuple[T, int, float]:
        """Run fn with per-call timeout and capped exponential backoff retry on transient errors."""
        attempts = 0
        retries = 0
        t0_total = time.perf_counter()

        while True:
            attempts += 1
            t0 = time.perf_counter()
            self.tracer.record(
                "provider_call_start",
                {"operation": operation_name, "attempt": attempts},
            )
            try:
                with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                    fut = pool.submit(fn)
                    result = fut.result(timeout=self.config.timeout_seconds)
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                self.tracer.record(
                    "provider_call_end",
                    {"operation": operation_name, "attempt": attempts, "status": "ok"},
                    duration_ms=elapsed_ms,
                )
                return result, retries, (time.perf_counter() - t0_total) * 1000.0
            except concurrent.futures.TimeoutError:
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                self.tracer.record(
                    "provider_timeout",
                    {
                        "operation": operation_name,
                        "attempt": attempts,
                        "timeout_seconds": self.config.timeout_seconds,
                    },
                    duration_ms=elapsed_ms,
                )
                raise CallTimeoutError(self.config.timeout_seconds)
            except TransientProviderError as exc:
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                if retries >= self.config.max_retries:
                    self.tracer.record(
                        "retry_exhausted",
                        {
                            "operation": operation_name,
                            "attempts": attempts,
                            "max_retries": self.config.max_retries,
                            "error": exc.message,
                        },
                        duration_ms=elapsed_ms,
                    )
                    raise
                retries += 1
                delay = min(
                    self.config.max_backoff_seconds,
                    self.config.base_backoff_seconds * (2 ** (retries - 1)),
                )
                jitter = self._rng.uniform(0.0, delay * 0.25)
                sleep_s = delay + jitter
                self.tracer.record(
                    "provider_retry",
                    {
                        "operation": operation_name,
                        "retry_number": retries,
                        "max_retries": self.config.max_retries,
                        "backoff_seconds": round(sleep_s, 4),
                        "reason": exc.message,
                    },
                    duration_ms=elapsed_ms,
                )
                time.sleep(sleep_s)

    def validate_label(self, raw_output: str) -> str:
        """Strictly validate model output against allowed labels; quarantine invalid responses."""
        cleaned = (raw_output or "").strip().lower().strip(".!?,;: \"\'")
        if cleaned in self.config.allowed_labels:
            self.tracer.record(
                "output_validated",
                {"predicted_label": cleaned, "valid": True},
            )
            return cleaned
        self.tracer.record(
            "output_quarantined",
            {
                "raw_output": (raw_output or "")[:200],
                "allowed_labels": list(self.config.allowed_labels),
                "valid": False,
            },
        )
        raise OutputValidationError(raw_output, self.config.allowed_labels)
