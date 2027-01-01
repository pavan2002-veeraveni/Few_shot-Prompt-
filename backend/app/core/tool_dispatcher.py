from __future__ import annotations

import hashlib
import json
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

from pydantic import ValidationError

from app.core.guardrails import (
    CallTimeoutError,
    GuardrailConfig,
    GuardrailController,
    TraceCollector,
    TransientProviderError,
)
from app.core.tool_registry import SideEffectLevel, ToolRegistry

DEFAULT_ASSESSMENT_PERMISSIONS: frozenset[str] = frozenset(
    {"datasets:read", "exemplars:read", "experiments:run", "tickets:route"}
)


@dataclass(frozen=True)
class CallerContext:
    actor: str = "system"
    roles: frozenset[str] = field(default_factory=lambda: frozenset({"assessor"}))
    permissions: frozenset[str] = DEFAULT_ASSESSMENT_PERMISSIONS
    correlation_id: str = field(default_factory=lambda: str(uuid.uuid4()))


@dataclass(frozen=True)
class ToolCallRequest:
    call_id: str
    tool_name: str
    arguments: dict[str, Any] | str
    idempotency_key: str | None = None


@dataclass
class ToolCallResult:
    call_id: str
    tool_name: str
    ok: bool
    output: dict[str, Any] | None = None
    error_code: str | None = None
    error_message: str | None = None
    duration_ms: float = 0.0
    retries: int = 0
    deduplicated: bool = False
    correlation_id: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "call_id": self.call_id,
            "tool_name": self.tool_name,
            "ok": self.ok,
            "output": self.output,
            "error_code": self.error_code,
            "error_message": self.error_message,
            "duration_ms": round(self.duration_ms, 3),
            "retries": self.retries,
            "deduplicated": self.deduplicated,
            "correlation_id": self.correlation_id,
        }

    def to_tool_message(self) -> dict[str, str]:
        """Format result strictly as an OpenAI-compatible role='tool' message."""
        payload = (
            {"ok": True, "result": self.output, "deduplicated": self.deduplicated}
            if self.ok
            else {
                "ok": False,
                "error_code": self.error_code,
                "error_message": self.error_message,
            }
        )
        return {
            "role": "tool",
            "tool_call_id": self.call_id,
            "content": json.dumps(payload),
        }


class ToolDispatcher:
    """
    Validates and executes strictly registered tools with:
    - Unknown-tool rejection
    - JSON parsing & strict Pydantic input/output schema validation
    - Tool-level permission checks
    - Idempotency deduplication for side-effecting writes
    - Per-tool timeout & bounded retry via GuardrailController
    - Traceback-safe structured error responses & redacted tracing
    """

    def __init__(
        self,
        registry: ToolRegistry,
        tracer: TraceCollector | None = None,
        max_retries: int = 2,
        base_backoff_seconds: float = 0.02,
    ) -> None:
        self.registry = registry
        self.tracer = tracer if tracer is not None else TraceCollector()
        self.max_retries = max_retries
        self.base_backoff_seconds = base_backoff_seconds
        self._idempotency_cache: dict[str, ToolCallResult] = {}
        self._lock = threading.Lock()

    def _record_trace(self, event_type: str, attrs: dict[str, Any], duration_ms: float | None = None) -> None:
        with self._lock:
            self.tracer.record(event_type, attrs, duration_ms=duration_ms)

    def _idempotency_token(self, tool_name: str, request: ToolCallRequest, args_dict: dict[str, Any]) -> str:
        if request.idempotency_key:
            return f"{tool_name}:{request.idempotency_key}"
        canonical = json.dumps(args_dict, sort_keys=True, separators=(",", ":"))
        digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        return f"{tool_name}:auto:{digest}"

    def dispatch(self, request: ToolCallRequest, caller: CallerContext | None = None) -> ToolCallResult:
        ctx = caller or CallerContext()
        t0 = time.perf_counter()

        # 1. Registry allowlist check (no arbitrary dispatch)
        tool = self.registry.get(request.tool_name)
        if tool is None:
            res = ToolCallResult(
                call_id=request.call_id,
                tool_name=request.tool_name,
                ok=False,
                error_code="UNKNOWN_TOOL",
                error_message=f"Tool '{request.tool_name}' is not in the approved registry.",
                duration_ms=(time.perf_counter() - t0) * 1000.0,
                correlation_id=ctx.correlation_id,
            )
            self._record_trace("tool_rejected", res.to_dict(), duration_ms=res.duration_ms)
            return res

        # 2. Tool-level permission check
        missing_perms = tool.required_permissions - ctx.permissions
        if missing_perms:
            res = ToolCallResult(
                call_id=request.call_id,
                tool_name=request.tool_name,
                ok=False,
                error_code="UNAUTHORIZED_TOOL",
                error_message=f"Caller lacks required permission(s): {sorted(missing_perms)}.",
                duration_ms=(time.perf_counter() - t0) * 1000.0,
                correlation_id=ctx.correlation_id,
            )
            self._record_trace("tool_unauthorized", res.to_dict(), duration_ms=res.duration_ms)
            return res

        # 3. Parse arguments safely
        raw_args: Any = request.arguments
        if isinstance(raw_args, str):
            try:
                raw_args = json.loads(raw_args)
            except json.JSONDecodeError as exc:
                res = ToolCallResult(
                    call_id=request.call_id,
                    tool_name=request.tool_name,
                    ok=False,
                    error_code="MALFORMED_ARGUMENTS",
                    error_message=f"Tool arguments are not valid JSON: {exc.msg}",
                    duration_ms=(time.perf_counter() - t0) * 1000.0,
                    correlation_id=ctx.correlation_id,
                )
                self._record_trace("tool_rejected", res.to_dict(), duration_ms=res.duration_ms)
                return res

        if not isinstance(raw_args, dict):
            res = ToolCallResult(
                call_id=request.call_id,
                tool_name=request.tool_name,
                ok=False,
                error_code="MALFORMED_ARGUMENTS",
                error_message="Tool arguments must be a JSON object.",
                duration_ms=(time.perf_counter() - t0) * 1000.0,
                correlation_id=ctx.correlation_id,
            )
            self._record_trace("tool_rejected", res.to_dict(), duration_ms=res.duration_ms)
            return res

        # 4. Strict Pydantic input schema validation (rejects missing, invalid, extra keys)
        try:
            validated_input = tool.input_schema.model_validate(raw_args)
        except ValidationError as exc:
            err_summary = "; ".join(
                f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in exc.errors()[:4]
            )
            res = ToolCallResult(
                call_id=request.call_id,
                tool_name=request.tool_name,
                ok=False,
                error_code="INVALID_ARGUMENTS",
                error_message=f"Schema validation failed: {err_summary}",
                duration_ms=(time.perf_counter() - t0) * 1000.0,
                correlation_id=ctx.correlation_id,
            )
            self._record_trace("tool_rejected", res.to_dict(), duration_ms=res.duration_ms)
            return res

        # 5. Idempotency deduplication for side-effecting writes
        idem_key: str | None = None
        if tool.side_effect == SideEffectLevel.WRITE_IDEMPOTENT:
            idem_key = self._idempotency_token(tool.name, request, raw_args)
            with self._lock:
                cached = self._idempotency_cache.get(idem_key)
            if cached is not None:
                dup = ToolCallResult(
                    call_id=request.call_id,
                    tool_name=tool.name,
                    ok=cached.ok,
                    output=cached.output,
                    duration_ms=(time.perf_counter() - t0) * 1000.0,
                    deduplicated=True,
                    correlation_id=ctx.correlation_id,
                )
                self._record_trace("tool_deduplicated", dup.to_dict(), duration_ms=dup.duration_ms)
                return dup

        # 6. Execute handler under timeout + bounded retry (thread-safe local tracer)
        local_tracer = TraceCollector()
        ctrl = GuardrailController(
            GuardrailConfig(
                timeout_seconds=tool.timeout_seconds,
                max_retries=self.max_retries,
                base_backoff_seconds=self.base_backoff_seconds,
            ),
            local_tracer,
        )
        try:
            raw_output, retries, latency_ms = ctrl.execute_with_timeout_and_retry(
                lambda: tool.handler(validated_input),
                operation_name=f"tool:{tool.name}:{request.call_id}",
            )
        except CallTimeoutError as exc:
            res = ToolCallResult(
                call_id=request.call_id,
                tool_name=tool.name,
                ok=False,
                error_code=exc.code,
                error_message=exc.message,
                duration_ms=(time.perf_counter() - t0) * 1000.0,
                correlation_id=ctx.correlation_id,
            )
            self._record_trace("tool_timeout", res.to_dict(), duration_ms=res.duration_ms)
            return res
        except TransientProviderError as exc:
            res = ToolCallResult(
                call_id=request.call_id,
                tool_name=tool.name,
                ok=False,
                error_code=exc.code,
                error_message=exc.message,
                duration_ms=(time.perf_counter() - t0) * 1000.0,
                retries=self.max_retries,
                correlation_id=ctx.correlation_id,
            )
            self._record_trace("tool_error", res.to_dict(), duration_ms=res.duration_ms)
            return res
        except Exception as exc:
            # Never leak Python tracebacks to the model or API caller
            res = ToolCallResult(
                call_id=request.call_id,
                tool_name=tool.name,
                ok=False,
                error_code="TOOL_EXECUTION_ERROR",
                error_message=f"{exc.__class__.__name__}: {str(exc)[:240]}",
                duration_ms=(time.perf_counter() - t0) * 1000.0,
                correlation_id=ctx.correlation_id,
            )
            self._record_trace("tool_error", res.to_dict(), duration_ms=res.duration_ms)
            return res

        # 7. Strict output schema validation
        try:
            validated_output = tool.output_schema.model_validate(raw_output).model_dump()
        except ValidationError:
            res = ToolCallResult(
                call_id=request.call_id,
                tool_name=tool.name,
                ok=False,
                error_code="INVALID_TOOL_OUTPUT",
                error_message=f"Tool '{tool.name}' returned output failing schema validation.",
                duration_ms=(time.perf_counter() - t0) * 1000.0,
                retries=retries,
                correlation_id=ctx.correlation_id,
            )
            self._record_trace("tool_error", res.to_dict(), duration_ms=res.duration_ms)
            return res

        res = ToolCallResult(
            call_id=request.call_id,
            tool_name=tool.name,
            ok=True,
            output=validated_output,
            duration_ms=latency_ms,
            retries=retries,
            correlation_id=ctx.correlation_id,
        )
        if idem_key is not None:
            with self._lock:
                self._idempotency_cache[idem_key] = res

        self._record_trace(
            "tool_executed",
            {
                "call_id": res.call_id,
                "tool_name": res.tool_name,
                "side_effect": tool.side_effect.value,
                "parallel_safe": tool.parallel_safe,
                "retries": res.retries,
                "correlation_id": res.correlation_id,
                "ok": True,
            },
            duration_ms=res.duration_ms,
        )
        return res
