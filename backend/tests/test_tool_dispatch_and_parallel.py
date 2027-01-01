from __future__ import annotations

import json
import threading
import time

import pytest
from pydantic import BaseModel, ConfigDict

from app.core.agent_stretch import run_bounded_tool_agent_loop
from app.core.guardrails import TraceCollector, TransientProviderError
from app.core.parallel_executor import ParallelToolExecutor
from app.core.tool_dispatcher import CallerContext, ToolCallRequest, ToolDispatcher
from app.core.tool_registry import (
    SideEffectLevel,
    ToolDefinition,
    ToolRegistry,
    build_assessment_tool_registry,
)


# ---------------------------------------------------------------------------
# Strict Tool Registry & OpenAI Schema Export
# ---------------------------------------------------------------------------
def test_registry_lists_tools_and_exports_openai_schemas(demo_exemplars, demo_test_50, mock_provider):
    reg = build_assessment_tool_registry(demo_exemplars, demo_test_50, mock_provider)
    names = reg.list_names()
    assert names == [
        "check_leakage",
        "classify_ticket",
        "evaluate_single_shot",
        "route_ticket",
        "select_exemplars",
    ]
    schemas = reg.to_openai_tools()
    assert len(schemas) == 5
    for s in schemas:
        assert s["type"] == "function"
        assert "name" in s["function"]
        assert s["function"]["parameters"]["additionalProperties"] is False

    # Duplicate registration must be rejected
    dup = reg.get("check_leakage")
    assert dup is not None
    with pytest.raises(ValueError, match="already registered"):
        reg.register(dup)


# ---------------------------------------------------------------------------
# Strict Tool Dispatcher Validation, Authz, Idempotency & Error Handling
# ---------------------------------------------------------------------------
def test_dispatcher_valid_execution_and_error_paths(demo_exemplars, demo_test_50, mock_provider):
    sink: dict[str, dict] = {}
    reg = build_assessment_tool_registry(demo_exemplars, demo_test_50, mock_provider, routed_sink=sink)
    tracer = TraceCollector()
    disp = ToolDispatcher(reg, tracer=tracer)
    caller = CallerContext(actor="qa-user", correlation_id="corr-123")

    # 1. Valid read-only call
    r_leak = disp.dispatch(ToolCallRequest("c1", "check_leakage", {}), caller)
    assert r_leak.ok is True
    assert r_leak.output == {"clean": True, "exemplar_count": 24, "test_count": 50, "overlap_count": 0}
    msg = r_leak.to_tool_message()
    assert msg["role"] == "tool" and msg["tool_call_id"] == "c1"
    assert json.loads(msg["content"])["ok"] is True

    # 2. Unknown tool rejected
    r_unk = disp.dispatch(ToolCallRequest("c2", "drop_database", {}), caller)
    assert r_unk.ok is False and r_unk.error_code == "UNKNOWN_TOOL"

    # 3. Malformed JSON arguments rejected
    r_bad_json = disp.dispatch(ToolCallRequest("c3", "select_exemplars", "{not-json"), caller)
    assert r_bad_json.ok is False and r_bad_json.error_code == "MALFORMED_ARGUMENTS"

    # 4. Non-object JSON arguments rejected
    r_arr = disp.dispatch(ToolCallRequest("c4", "select_exemplars", '["list"]'), caller)
    assert r_arr.ok is False and r_arr.error_code == "MALFORMED_ARGUMENTS"

    # 5. Missing required argument rejected
    r_miss = disp.dispatch(ToolCallRequest("c5", "select_exemplars", {"k": 3}), caller)
    assert r_miss.ok is False and r_miss.error_code == "INVALID_ARGUMENTS"

    # 6. Extra/unexpected argument rejected (strict extra='forbid')
    r_extra = disp.dispatch(ToolCallRequest("c6", "check_leakage", {"unexpected": 1}), caller)
    assert r_extra.ok is False and r_extra.error_code == "INVALID_ARGUMENTS"

    # 7. Unauthorized tool execution rejected
    readonly_caller = CallerContext(
        actor="viewer",
        roles=frozenset({"viewer"}),
        permissions=frozenset({"datasets:read"}),
        correlation_id="corr-auth",
    )
    r_unauth = disp.dispatch(
        ToolCallRequest("c7", "route_ticket", {"ticket_id": "T-1", "label": "billing"}),
        readonly_caller,
    )
    assert r_unauth.ok is False and r_unauth.error_code == "UNAUTHORIZED_TOOL"

    # 8. Idempotent duplicate side-effect prevention
    r_route1 = disp.dispatch(
        ToolCallRequest("c8", "route_ticket", {"ticket_id": "T-9", "label": "billing"}, idempotency_key="idem-t9"),
        caller,
    )
    r_route2 = disp.dispatch(
        ToolCallRequest("c9", "route_ticket", {"ticket_id": "T-9", "label": "billing"}, idempotency_key="idem-t9"),
        caller,
    )
    assert r_route1.ok is True and r_route1.deduplicated is False
    assert r_route2.ok is True and r_route2.deduplicated is True
    assert r_route2.output == r_route1.output
    assert len(sink) == 1


def test_dispatcher_timeout_exception_retry_and_bad_output():
    class StrictIn(BaseModel):
        model_config = ConfigDict(extra="forbid")
        mode: str = "ok"

    class StrictOut(BaseModel):
        model_config = ConfigDict(extra="forbid")
        value: int

    attempts = {"transient": 0}

    def _handler(args: StrictIn) -> dict:
        if args.mode == "slow":
            time.sleep(0.25)
            return {"value": 1}
        if args.mode == "boom":
            raise RuntimeError("sensitive internal detail")
        if args.mode == "bad_out":
            return {"wrong": "shape"}
        if args.mode == "flaky":
            attempts["transient"] += 1
            if attempts["transient"] == 1:
                raise TransientProviderError("Simulated 429")
            return {"value": 42}
        return {"value": 7}

    reg = ToolRegistry()
    reg.register(
        ToolDefinition(
            name="probe_tool",
            description="Synthetic probe tool for dispatcher guardrail testing.",
            input_schema=StrictIn,
            output_schema=StrictOut,
            handler=_handler,
            timeout_seconds=0.05,
            side_effect=SideEffectLevel.COMPUTE,
            parallel_safe=True,
        )
    )
    disp = ToolDispatcher(reg, tracer=TraceCollector(), max_retries=2, base_backoff_seconds=0.005)
    caller = CallerContext(permissions=frozenset())

    r_timeout = disp.dispatch(ToolCallRequest("t1", "probe_tool", {"mode": "slow"}), caller)
    assert r_timeout.ok is False and r_timeout.error_code == "CALL_TIMEOUT"

    r_boom = disp.dispatch(ToolCallRequest("t2", "probe_tool", {"mode": "boom"}), caller)
    assert r_boom.ok is False and r_boom.error_code == "TOOL_EXECUTION_ERROR"
    assert "Traceback" not in (r_boom.error_message or "")

    r_bad_out = disp.dispatch(ToolCallRequest("t3", "probe_tool", {"mode": "bad_out"}), caller)
    assert r_bad_out.ok is False and r_bad_out.error_code == "INVALID_TOOL_OUTPUT"

    r_flaky = disp.dispatch(ToolCallRequest("t4", "probe_tool", {"mode": "flaky"}), caller)
    assert r_flaky.ok is True and r_flaky.output == {"value": 42} and r_flaky.retries == 1


# ---------------------------------------------------------------------------
# Controlled Parallel Execution & Dependency Stages
# ---------------------------------------------------------------------------
def test_parallel_executor_real_concurrency_order_and_partial_failure():
    class SleepIn(BaseModel):
        model_config = ConfigDict(extra="forbid")
        delay: float
        label: str
        fail: bool = False

    class SleepOut(BaseModel):
        model_config = ConfigDict(extra="forbid")
        label: str

    seq_order: list[str] = []
    lock = threading.Lock()

    def _sleep_handler(args: SleepIn) -> dict:
        if args.fail:
            raise ValueError("intentional sibling failure")
        time.sleep(args.delay)
        return {"label": args.label}

    def _seq_handler(args: SleepIn) -> dict:
        with lock:
            seq_order.append(args.label)
        time.sleep(args.delay)
        return {"label": args.label}

    reg = ToolRegistry()
    reg.register(
        ToolDefinition("par_op", "Parallel test op", SleepIn, SleepOut, _sleep_handler, timeout_seconds=2.0, parallel_safe=True)
    )
    reg.register(
        ToolDefinition("seq_op", "Sequential test op", SleepIn, SleepOut, _seq_handler, timeout_seconds=2.0, parallel_safe=False)
    )

    tracer = TraceCollector()
    executor = ParallelToolExecutor(ToolDispatcher(reg, tracer=tracer), max_workers=4)
    caller = CallerContext(permissions=frozenset())

    # Earlier items sleep longer than later items -> verifies deterministic result ordering + real speedup
    reqs = [
        ToolCallRequest("p0", "par_op", {"delay": 0.16, "label": "first"}),
        ToolCallRequest("p1", "par_op", {"delay": 0.12, "label": "second"}),
        ToolCallRequest("p2", "par_op", {"delay": 0.08, "label": "third"}),
        ToolCallRequest("p3", "par_op", {"delay": 0.05, "label": "boom", "fail": True}),
        ToolCallRequest("s0", "seq_op", {"delay": 0.01, "label": "seq-a"}),
        ToolCallRequest("s1", "seq_op", {"delay": 0.01, "label": "seq-b"}),
    ]
    results = executor.execute_batch(reqs, caller=caller)

    assert [r.call_id for r in results] == ["p0", "p1", "p2", "p3", "s0", "s1"]
    assert results[0].ok and results[1].ok and results[2].ok
    assert not results[3].ok and results[3].error_code == "TOOL_EXECUTION_ERROR"
    assert results[4].ok and results[5].ok
    assert seq_order == ["seq-a", "seq-b"]

    batch_evt = [e for e in tracer.events if e["event_type"] == "parallel_batch_completed"][-1]
    assert batch_evt["attributes"]["parallel_count"] == 4
    assert batch_evt["attributes"]["sequential_count"] == 2
    assert batch_evt["attributes"]["speedup_factor"] > 1.5

    # Staged dependency execution & cancellation
    stages = executor.execute_stages(
        [
            [ToolCallRequest("st1", "par_op", {"delay": 0.01, "label": "s1"})],
            [ToolCallRequest("st2", "par_op", {"delay": 0.01, "label": "s2"})],
        ],
        caller=caller,
    )
    assert len(stages) == 2 and stages[0][0].ok and stages[1][0].ok

    cancelled = executor.execute_batch(
        [ToolCallRequest("cx", "par_op", {"delay": 0.01, "label": "skip"})],
        caller=caller,
        cancel_check=lambda: True,
    )
    assert not cancelled[0].ok and cancelled[0].error_code == "CANCELLED"


# ---------------------------------------------------------------------------
# Controlled Bounded Multi-Step Agent Execution Loop
# ---------------------------------------------------------------------------
def test_bounded_tool_agent_loop_and_limits(demo_exemplars, demo_test_50, mock_provider):
    out = run_bounded_tool_agent_loop(
        ticket_id="T-101",
        ticket_text="My Visa card was charged twice on my latest invoice.",
        exemplars=demo_exemplars,
        test_items=demo_test_50,
        provider=mock_provider,
        k=3,
    )
    assert out["terminated_reason"] == "completed"
    assert out["iterations"] == 4
    assert out["tool_calls_executed"] == 4
    assert out["final_response"] is not None

    # Every assistant tool_call must have a matching role='tool' message in conversation
    tc_ids = [
        tc["id"]
        for m in out["conversation"]
        if m.get("role") == "assistant"
        for tc in (m.get("tool_calls") or [])
    ]
    tool_msg_ids = [m["tool_call_id"] for m in out["conversation"] if m.get("role") == "tool"]
    assert tc_ids == tool_msg_ids
    assert any(e["event_type"] == "parallel_batch_completed" for e in out["trace"])

    # Hard max_iterations termination
    loop_iter = run_bounded_tool_agent_loop(
        ticket_id="T-102",
        ticket_text="Server returns 502 error on API.",
        exemplars=demo_exemplars,
        test_items=demo_test_50,
        provider=mock_provider,
        max_iterations=2,
        planner=lambda conv, it: {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {"id": f"inf_{it}", "type": "function", "function": {"name": "check_leakage", "arguments": "{}"}}
            ],
        },
    )
    assert loop_iter["terminated_reason"] == "MAX_ITERATIONS_EXCEEDED"
    assert loop_iter["iterations"] == 2

    # Hard max_tool_calls termination
    loop_calls = run_bounded_tool_agent_loop(
        ticket_id="T-103",
        ticket_text="Package arrived crushed.",
        exemplars=demo_exemplars,
        test_items=demo_test_50,
        provider=mock_provider,
        max_tool_calls=1,
    )
    assert loop_calls["terminated_reason"] == "MAX_TOOL_CALLS_EXCEEDED"
