from __future__ import annotations

from typing import Any

from app.core.evaluation import build_fewshot_messages
from app.core.guardrails import GuardrailConfig, GuardrailController, TraceCollector
from app.core.providers import ModelProvider
from app.core.selector import ExemplarRecord, ExemplarSelector

ROUTING_QUEUES = {
    "billing": "finance-ops-queue",
    "technical": "sre-tier2-queue",
    "account": "identity-security-queue",
    "shipping": "logistics-fulfillment-queue",
}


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
