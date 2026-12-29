from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Callable

from app.core.guardrails import (
    GuardrailConfig,
    GuardrailController,
    GuardrailError,
    TraceCollector,
)
from app.core.leakage import LeakageDetectedError, check_leakage
from app.core.normalization import estimate_tokens
from app.core.providers import ModelProvider
from app.core.selector import ExemplarRecord, ExemplarSelector

SYSTEM_PROMPT = (
    "Classify the support ticket into exactly one label: "
    "billing, technical, account, or shipping. Reply with only the label."
)


def build_fewshot_messages(
    query: str,
    exemplars: list[ExemplarRecord],
) -> list[dict[str, str]]:
    messages: list[dict[str, str]] = [{"role": "system", "content": SYSTEM_PROMPT}]
    for ex in exemplars:
        messages.append({"role": "user", "content": ex.input_text})
        messages.append({"role": "assistant", "content": ex.expected_label})
    messages.append({"role": "user", "content": query})
    return messages


@dataclass
class ItemOutcome:
    test_item_id: str
    expected_label: str
    predicted_label: str | None
    valid: bool
    correct: bool
    latency_ms: float
    prompt_tokens: int
    completion_tokens: int
    retries: int
    selected_exemplar_ids: list[str]
    ordering: str
    error_code: str | None = None
    error_message: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "test_item_id": self.test_item_id,
            "expected_label": self.expected_label,
            "predicted_label": self.predicted_label,
            "valid": self.valid,
            "correct": self.correct,
            "latency_ms": round(self.latency_ms, 3),
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "retries": self.retries,
            "selected_exemplar_ids": self.selected_exemplar_ids,
            "ordering": self.ordering,
            "error_code": self.error_code,
            "error_message": self.error_message,
        }


def evaluate_condition(
    exemplars: list[ExemplarRecord],
    test_items: list[dict[str, Any]],
    provider: ModelProvider,
    k: int,
    selection_mode: str,
    ordering: str,
    seed: int,
    guardrail_config: GuardrailConfig,
    tracer: TraceCollector,
    cancel_check: Callable[[], bool] | None = None,
) -> dict[str, Any]:
    """Run a single bounded evaluation condition over test_items."""
    # Fail closed on leakage before any model call
    leak_report = check_leakage(
        [{"id": e.id, "input_text": e.input_text} for e in exemplars],
        test_items,
    )
    tracer.record("leakage_check", leak_report.to_dict())
    if not leak_report.clean:
        raise LeakageDetectedError(leak_report)

    controller = GuardrailController(guardrail_config, tracer)
    selector = ExemplarSelector(exemplars, provider)
    outcomes: list[ItemOutcome] = []
    cancelled = False
    terminated_reason = "completed"

    for item in test_items:
        if cancel_check and cancel_check():
            cancelled = True
            terminated_reason = "cancelled"
            tracer.record("run_cancelled", {"completed_items": len(outcomes)})
            break

        try:
            controller.consume_step(label=f"item:{item['id']}")
        except GuardrailError as exc:
            terminated_reason = exc.code
            outcomes.append(
                ItemOutcome(
                    test_item_id=str(item["id"]),
                    expected_label=item["expected_label"],
                    predicted_label=None,
                    valid=False,
                    correct=False,
                    latency_ms=0.0,
                    prompt_tokens=0,
                    completion_tokens=0,
                    retries=0,
                    selected_exemplar_ids=[],
                    ordering=ordering,
                    error_code=exc.code,
                    error_message=exc.message,
                )
            )
            break

        selected = selector.select(
            query=item["input_text"],
            k=k,
            mode=selection_mode,
            ordering=ordering,
            seed=seed,
        )
        selected_ids = [s.id for s in selected]
        tracer.record(
            "exemplars_selected",
            {
                "test_item_id": str(item["id"]),
                "k": k,
                "selection_mode": selection_mode,
                "ordering": ordering,
                "selected_exemplar_ids": selected_ids,
                "similarity_backend": provider.embedding_model_name,
                "is_mock": provider.is_mock,
            },
        )

        messages = build_fewshot_messages(item["input_text"], selected)
        est_tokens = estimate_tokens("\n".join(m["content"] for m in messages)) + 16

        t0 = time.perf_counter()
        try:
            controller.check_and_reserve_tokens(est_tokens)
            comp, retries, latency_ms = controller.execute_with_timeout_and_retry(
                lambda m=messages: provider.complete(m, temperature=0.0),
                operation_name=f"classify:{item['id']}",
            )
            label = controller.validate_label(comp.content)
            correct = label == item["expected_label"].strip().lower()
            outcomes.append(
                ItemOutcome(
                    test_item_id=str(item["id"]),
                    expected_label=item["expected_label"],
                    predicted_label=label,
                    valid=True,
                    correct=correct,
                    latency_ms=latency_ms,
                    prompt_tokens=comp.prompt_tokens,
                    completion_tokens=comp.completion_tokens,
                    retries=retries,
                    selected_exemplar_ids=selected_ids,
                    ordering=ordering,
                )
            )
        except GuardrailError as exc:
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            outcomes.append(
                ItemOutcome(
                    test_item_id=str(item["id"]),
                    expected_label=item["expected_label"],
                    predicted_label=None,
                    valid=False,
                    correct=False,
                    latency_ms=elapsed_ms,
                    prompt_tokens=0,
                    completion_tokens=0,
                    retries=0,
                    selected_exemplar_ids=selected_ids,
                    ordering=ordering,
                    error_code=exc.code,
                    error_message=exc.message,
                )
            )

    total = len(test_items)
    valid_count = sum(1 for o in outcomes if o.valid)
    invalid_count = len(outcomes) - valid_count
    correct_count = sum(1 for o in outcomes if o.valid and o.correct)
    accuracy = correct_count / total if total > 0 else 0.0
    total_prompt_tokens = sum(o.prompt_tokens for o in outcomes)
    total_completion_tokens = sum(o.completion_tokens for o in outcomes)
    avg_latency = (
        sum(o.latency_ms for o in outcomes) / len(outcomes) if outcomes else 0.0
    )

    summary = {
        "shots": k,
        "selection_mode": selection_mode,
        "ordering": ordering,
        "seed": seed,
        "provider": provider.provider_name,
        "model": provider.model_name,
        "embedding_model": provider.embedding_model_name,
        "is_mock": provider.is_mock,
        "test_count": total,
        "evaluated_count": len(outcomes),
        "valid_count": valid_count,
        "invalid_or_failed_count": invalid_count,
        "correct_count": correct_count,
        "accuracy": round(accuracy, 4),
        "avg_latency_ms": round(avg_latency, 3),
        "total_prompt_tokens": total_prompt_tokens,
        "total_completion_tokens": total_completion_tokens,
        "cancelled": cancelled,
        "terminated_reason": terminated_reason,
    }
    tracer.record("condition_summary", summary)
    return {
        "summary": summary,
        "outcomes": [o.to_dict() for o in outcomes],
    }


def run_static_vs_dynamic(
    exemplars: list[ExemplarRecord],
    test_items: list[dict[str, Any]],
    provider: ModelProvider,
    k: int = 3,
    seed: int = 42,
    guardrail_config: GuardrailConfig | None = None,
    tracer: TraceCollector | None = None,
    cancel_check: Callable[[], bool] | None = None,
) -> dict[str, Any]:
    tracer = tracer or TraceCollector()
    cfg = guardrail_config or GuardrailConfig()
    static_res = evaluate_condition(
        exemplars, test_items, provider, k=k, selection_mode="static",
        ordering="original", seed=seed, guardrail_config=cfg, tracer=tracer,
        cancel_check=cancel_check,
    )
    dynamic_res = evaluate_condition(
        exemplars, test_items, provider, k=k, selection_mode="dynamic",
        ordering="original", seed=seed, guardrail_config=cfg, tracer=tracer,
        cancel_check=cancel_check,
    )
    delta = round(dynamic_res["summary"]["accuracy"] - static_res["summary"]["accuracy"], 4)
    return {
        "task": "static_vs_dynamic",
        "k": k,
        "static": static_res["summary"],
        "dynamic": dynamic_res["summary"],
        "accuracy_delta_dynamic_minus_static": delta,
        "outcomes": {
            "static": static_res["outcomes"],
            "dynamic": dynamic_res["outcomes"],
        },
        "trace_count": len(tracer.events),
    }


def run_shot_curve(
    exemplars: list[ExemplarRecord],
    test_items: list[dict[str, Any]],
    provider: ModelProvider,
    shot_counts: tuple[int, ...] = (0, 1, 3, 5, 8),
    selection_mode: str = "dynamic",
    seed: int = 42,
    guardrail_config: GuardrailConfig | None = None,
    tracer: TraceCollector | None = None,
    cancel_check: Callable[[], bool] | None = None,
) -> dict[str, Any]:
    if len(test_items) < 50:
        raise ValueError(
            f"Shot-curve task requires at least 50 held-out test items; found {len(test_items)}."
        )
    fixed_test = test_items[:50]
    tracer = tracer or TraceCollector()
    cfg = guardrail_config or GuardrailConfig(step_limit=500, token_budget=250000)

    points: list[dict[str, Any]] = []
    outcomes_by_k: dict[str, list[dict[str, Any]]] = {}
    for k in shot_counts:
        res = evaluate_condition(
            exemplars, fixed_test, provider, k=k, selection_mode=selection_mode,
            ordering="original", seed=seed, guardrail_config=cfg, tracer=tracer,
            cancel_check=cancel_check,
        )
        points.append(res["summary"])
        outcomes_by_k[str(k)] = res["outcomes"]

    return {
        "task": "shot_curve",
        "test_set_size": len(fixed_test),
        "shot_counts": list(shot_counts),
        "selection_mode": selection_mode,
        "curve": points,
        "outcomes_by_shot": outcomes_by_k,
        "trace_count": len(tracer.events),
    }


def run_order_effects(
    exemplars: list[ExemplarRecord],
    test_items: list[dict[str, Any]],
    provider: ModelProvider,
    k: int = 5,
    selection_mode: str = "dynamic",
    seed: int = 42,
    guardrail_config: GuardrailConfig | None = None,
    tracer: TraceCollector | None = None,
    cancel_check: Callable[[], bool] | None = None,
) -> dict[str, Any]:
    tracer = tracer or TraceCollector()
    cfg = guardrail_config or GuardrailConfig(step_limit=500, token_budget=250000)

    conditions: dict[str, dict[str, Any]] = {}
    outcomes: dict[str, list[dict[str, Any]]] = {}
    for ordering in ("original", "reversed", "shuffled"):
        res = evaluate_condition(
            exemplars, test_items, provider, k=k, selection_mode=selection_mode,
            ordering=ordering, seed=seed, guardrail_config=cfg, tracer=tracer,
            cancel_check=cancel_check,
        )
        conditions[ordering] = res["summary"]
        outcomes[ordering] = res["outcomes"]

    orig_acc = conditions["original"]["accuracy"]
    return {
        "task": "order_effects",
        "k": k,
        "seed": seed,
        "conditions": conditions,
        "deltas_vs_original": {
            "reversed": round(conditions["reversed"]["accuracy"] - orig_acc, 4),
            "shuffled": round(conditions["shuffled"]["accuracy"] - orig_acc, 4),
        },
        "outcomes": outcomes,
        "trace_count": len(tracer.events),
    }
