from __future__ import annotations

import json
import uuid
from typing import Any, Callable

from app.core.evaluation import build_fewshot_messages
from app.core.guardrails import GuardrailConfig, GuardrailController, TraceCollector
from app.core.parallel_executor import ParallelToolExecutor
from app.core.providers import ModelProvider
from app.core.selector import ExemplarRecord, ExemplarSelector
from app.core.tool_dispatcher import CallerContext, ToolCallRequest, ToolDispatcher
from app.core.tool_registry import ROUTING_QUEUES, ToolRegistry, build_assessment_tool_registry


def run_topic1_agent_with_fewshot(
    ticket_text: str,
    exemplars: list[ExemplarRecord],
    provider: ModelProvider,
    k: int = 3,
) -> dict[str, Any]:
    """
    Stretch Task: Topic 1 goal-driven agent loop comparing 0-shot vs k-shot dynamic
    exemplar selection and recording how few-shot prompting changes the agent's routing action.
    """
    tracer = TraceCollector()
    controller = GuardrailController(GuardrailConfig(step_limit=10), tracer)
    selector = ExemplarSelector(exemplars, provider)

    def _agent_step(shots_k: int) -> dict[str, Any]:
        controller.consume_step(label=f"agent_k={shots_k}")
        selected = selector.select(ticket_text, k=shots_k, mode="dynamic")
        messages = build_fewshot_messages(ticket_text, selected)
        comp, retries, latency_ms = controller.execute_with_timeout_and_retry(
            lambda: provider.complete(messages),
            operation_name=f"agent_classify_k={shots_k}",
        )
        label = controller.validate_label(comp.content)
        action = f"route_ticket(queue='{ROUTING_QUEUES[label]}')"
        tracer.record(
            "agent_action_decided",
            {
                "k": shots_k,
                "selected_exemplar_ids": [e.id for e in selected],
                "predicted_label": label,
                "tool_action": action,
            },
        )
        return {
            "k": shots_k,
            "selected_exemplar_ids": [e.id for e in selected],
            "predicted_label": label,
            "tool_action": action,
            "latency_ms": round(latency_ms, 3),
        }

    zero_shot = _agent_step(0)
    few_shot = _agent_step(k)

    return {
        "goal": "Triage incoming support ticket and route to the correct operations queue",
        "ticket": ticket_text,
        "zero_shot_decision": zero_shot,
        "few_shot_decision": few_shot,
        "behavior_changed": zero_shot["tool_action"] != few_shot["tool_action"],
        "trace": tracer.events,
    }


def _default_triage_planner(
    ticket_id: str,
    ticket_text: str,
    k: int,
) -> Callable[[list[dict[str, Any]], int], dict[str, Any]]:
    """
    Deterministic multi-step planner simulating an LLM choosing OpenAI-format tool_calls:
    - Iteration 1: parallel read-only leakage check + exemplar selection
    - Iteration 2: few-shot ticket classification
    - Iteration 3: idempotent ticket routing based on validated label
    - Iteration 4: final structured response
    """

    def _plan(conversation: list[dict[str, Any]], iteration: int) -> dict[str, Any]:
        if iteration == 1:
            return {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": f"call_leak_{iteration}",
                        "type": "function",
                        "function": {"name": "check_leakage", "arguments": json.dumps({})},
                    },
                    {
                        "id": f"call_sel_{iteration}",
                        "type": "function",
                        "function": {
                            "name": "select_exemplars",
                            "arguments": json.dumps({"query": ticket_text, "k": k, "mode": "dynamic"}),
                        },
                    },
                ],
            }
        if iteration == 2:
            return {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": f"call_cls_{iteration}",
                        "type": "function",
                        "function": {
                            "name": "classify_ticket",
                            "arguments": json.dumps({"query": ticket_text, "k": k, "mode": "dynamic"}),
                        },
                    }
                ],
            }
        if iteration == 3:
            last_tool = next((m for m in reversed(conversation) if m.get("role") == "tool"), None)
            label = "technical"
            if last_tool:
                payload = json.loads(last_tool["content"])
                if payload.get("ok"):
                    label = payload["result"]["predicted_label"]
            return {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": f"call_route_{iteration}",
                        "type": "function",
                        "function": {
                            "name": "route_ticket",
                            "arguments": json.dumps({"ticket_id": ticket_id, "label": label}),
                        },
                        "idempotency_key": f"route:{ticket_id}",
                    }
                ],
            }
        last_tool = next((m for m in reversed(conversation) if m.get("role") == "tool"), None)
        summary = json.loads(last_tool["content"]) if last_tool else {"ok": False}
        return {
            "role": "assistant",
            "content": json.dumps({"status": "routed", "ticket_id": ticket_id, "details": summary}),
            "tool_calls": [],
        }

    return _plan


def run_bounded_tool_agent_loop(
    ticket_id: str,
    ticket_text: str,
    exemplars: list[ExemplarRecord],
    test_items: list[dict[str, Any]],
    provider: ModelProvider,
    k: int = 3,
    max_iterations: int = 6,
    max_tool_calls: int = 10,
    max_workers: int = 4,
    caller: CallerContext | None = None,
    registry: ToolRegistry | None = None,
    planner: Callable[[list[dict[str, Any]], int], dict[str, Any]] | None = None,
    cancel_check: Callable[[], bool] | None = None,
) -> dict[str, Any]:
    """
    Bounded multi-step agent execution loop with strict tool registry, dispatcher,
    parallel execution for independent tools, matching role='tool' messages,
    correlation IDs, and safe iteration/call termination.
    """
    correlation_id = caller.correlation_id if caller else str(uuid.uuid4())
    ctx = caller or CallerContext(correlation_id=correlation_id)
    tracer = TraceCollector()
    active_registry = registry or build_assessment_tool_registry(exemplars, test_items, provider)
    dispatcher = ToolDispatcher(active_registry, tracer=tracer)
    executor = ParallelToolExecutor(dispatcher, max_workers=max_workers)
    plan_fn = planner or _default_triage_planner(ticket_id, ticket_text, k=k)

    conversation: list[dict[str, Any]] = [
        {
            "role": "system",
            "content": "Triage the support ticket safely using approved assessment tools.",
        },
        {"role": "user", "content": ticket_text},
    ]

    all_tool_results: list[dict[str, Any]] = []
    iterations = 0
    tool_calls_used = 0
    final_response: str | None = None
    terminated_reason = "completed"

    while True:
        if cancel_check and cancel_check():
            terminated_reason = "cancelled"
            tracer.record("agent_loop_cancelled", {"correlation_id": ctx.correlation_id, "iterations": iterations})
            break

        if iterations >= max_iterations:
            terminated_reason = "MAX_ITERATIONS_EXCEEDED"
            tracer.record(
                "agent_max_iterations_reached",
                {"correlation_id": ctx.correlation_id, "max_iterations": max_iterations},
            )
            break

        iterations += 1
        assistant_msg = plan_fn(conversation, iterations)
        tool_calls = assistant_msg.get("tool_calls") or []
        conversation.append(assistant_msg)

        if not tool_calls:
            final_response = assistant_msg.get("content")
            terminated_reason = "completed"
            break

        if tool_calls_used + len(tool_calls) > max_tool_calls:
            terminated_reason = "MAX_TOOL_CALLS_EXCEEDED"
            tracer.record(
                "agent_max_tool_calls_reached",
                {
                    "correlation_id": ctx.correlation_id,
                    "used": tool_calls_used,
                    "requested": len(tool_calls),
                    "max_tool_calls": max_tool_calls,
                },
            )
            break

        requests = [
            ToolCallRequest(
                call_id=str(tc.get("id") or f"call_{iterations}_{idx}"),
                tool_name=tc.get("function", {}).get("name", ""),
                arguments=tc.get("function", {}).get("arguments", {}),
                idempotency_key=tc.get("idempotency_key"),
            )
            for idx, tc in enumerate(tool_calls)
        ]
        tool_calls_used += len(requests)
        batch_results = executor.execute_batch(requests, caller=ctx, cancel_check=cancel_check)

        for res in batch_results:
            conversation.append(res.to_tool_message())
            all_tool_results.append(res.to_dict())

    return {
        "correlation_id": ctx.correlation_id,
        "ticket_id": ticket_id,
        "ticket_text": ticket_text,
        "iterations": iterations,
        "tool_calls_executed": tool_calls_used,
        "terminated_reason": terminated_reason,
        "final_response": final_response,
        "available_tools": active_registry.list_names(),
        "conversation": conversation,
        "tool_results": all_tool_results,
        "trace": tracer.events,
    }
