from __future__ import annotations

import argparse
import json
from pathlib import Path

from app.core.agent_stretch import run_bounded_tool_agent_loop, run_topic1_agent_with_fewshot
from app.core.evaluation import run_order_effects, run_shot_curve, run_static_vs_dynamic
from app.core.guardrails import (
    CallTimeoutError,
    GuardrailConfig,
    GuardrailController,
    OutputValidationError,
    StepLimitExceededError,
    TokenBudgetExceededError,
    TraceCollector,
)
from app.core.leakage import check_leakage
from app.core.normalization import content_hash
from app.core.plotting import render_shot_curve_chart
from app.core.providers import DeterministicMockProvider, build_provider
from app.core.selector import ExemplarRecord


def _load_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _to_exemplars(rows: list[dict]) -> list[ExemplarRecord]:
    return [
        ExemplarRecord(
            id=r["id"],
            input_text=r["input"],
            expected_label=r["output"],
            metadata=r.get("metadata", {}),
            licence=r.get("licence", "CC0-1.0"),
        )
        for r in rows
    ]


def _to_tests(rows: list[dict]) -> list[dict]:
    return [{"id": r["id"], "input_text": r["input"], "expected_label": r["output"]} for r in rows]


def main() -> None:
    parser = argparse.ArgumentParser(description="Topic 8 Few-Shot Prompting Assessment CLI")
    parser.add_argument(
        "task",
        choices=["task1", "task2", "task3", "task4", "task5", "guardrails", "stretch", "tool_agent"],
    )
    parser.add_argument("--provider", choices=["mock", "openai"], default="mock")
    parser.add_argument("--data-dir", type=Path, default=Path("../data"))
    parser.add_argument("--out-dir", type=Path, default=Path("../evidence"))
    args = parser.parse_args()

    args.out_dir.mkdir(parents=True, exist_ok=True)
    ex_rows = _load_jsonl(args.data_dir / "exemplars.jsonl")
    test_rows = _load_jsonl(args.data_dir / "test_set_50.jsonl")
    exemplars = _to_exemplars(ex_rows)
    tests = _to_tests(test_rows)
    provider = build_provider(args.provider)

    if args.task == "task1":
        hashes = {content_hash(r["input"]) for r in ex_rows}
        labels = {}
        for r in ex_rows:
            labels[r["output"]] = labels.get(r["output"], 0) + 1
        out = {
            "task": "task1_exemplar_bank",
            "total_exemplars": len(ex_rows),
            "unique_normalized_hashes": len(hashes),
            "label_distribution": labels,
            "licences": sorted({r.get("licence", "unknown") for r in ex_rows}),
        }
        (args.out_dir / "task1_exemplar_bank.json").write_text(json.dumps(out, indent=2))
        print(json.dumps(out, indent=2))

    elif args.task == "task2":
        res = run_static_vs_dynamic(exemplars, tests, provider, k=3, seed=42)
        (args.out_dir / "task2_static_vs_dynamic.json").write_text(json.dumps(res, indent=2))
        print(json.dumps({k: v for k, v in res.items() if k != "outcomes"}, indent=2))

    elif args.task == "task3":
        res = run_shot_curve(exemplars, tests, provider, shot_counts=(0, 1, 3, 5, 8), seed=42)
        chart_path = render_shot_curve_chart(res["curve"], args.out_dir / "task3_shot_curve.png")
        (args.out_dir / "task3_shot_curve.json").write_text(json.dumps(res, indent=2))
        print(json.dumps({"curve": res["curve"], "chart": str(chart_path)}, indent=2))

    elif args.task == "task4":
        res = run_order_effects(exemplars, tests, provider, k=8, seed=42)
        (args.out_dir / "task4_order_effects.json").write_text(json.dumps(res, indent=2))
        print(json.dumps({"conditions": res["conditions"], "deltas_vs_original": res["deltas_vs_original"]}, indent=2))

    elif args.task == "task5":
        rep = check_leakage(
            [{"id": e.id, "input_text": e.input_text} for e in exemplars],
            tests,
        )
        out = rep.to_dict()
        (args.out_dir / "task5_leakage_check.json").write_text(json.dumps(out, indent=2))
        print(json.dumps(out, indent=2))

    elif args.task == "guardrails":
        evidence = {}
        # 1. Step limit
        tr1 = TraceCollector()
        c1 = GuardrailController(GuardrailConfig(step_limit=2), tr1)
        try:
            for i in range(3):
                c1.consume_step(f"step_{i}")
        except StepLimitExceededError as exc:
            evidence["step_limit"] = {"error_code": exc.code, "message": exc.message, "trace": tr1.events}

        # 2. Timeout
        tr2 = TraceCollector()
        c2 = GuardrailController(GuardrailConfig(timeout_seconds=0.05), tr2)
        slow = DeterministicMockProvider(sleep_seconds=0.2)
        try:
            c2.execute_with_timeout_and_retry(lambda: slow.complete([{"role": "user", "content": "hi"}]), "slow_call")
        except CallTimeoutError as exc:
            evidence["timeout"] = {"error_code": exc.code, "message": exc.message, "trace": tr2.events}

        # 3. Exponential backoff retry
        tr3 = TraceCollector()
        c3 = GuardrailController(GuardrailConfig(max_retries=3, base_backoff_seconds=0.02), tr3)
        flaky = DeterministicMockProvider(fail_first_n=2)
        comp, retries, _ = c3.execute_with_timeout_and_retry(
            lambda: flaky.complete([{"role": "user", "content": "My Visa card was charged twice"}]),
            "flaky_call",
        )
        evidence["retry"] = {"recovered": True, "retries": retries, "content": comp.content, "trace": tr3.events}

        # 4. Token budget rejection
        tr4 = TraceCollector()
        c4 = GuardrailController(GuardrailConfig(token_budget=50), tr4)
        try:
            c4.check_and_reserve_tokens(120)
        except TokenBudgetExceededError as exc:
            evidence["token_budget"] = {"error_code": exc.code, "message": exc.message, "trace": tr4.events}

        # 5. Output validation quarantine
        tr5 = TraceCollector()
        c5 = GuardrailController(GuardrailConfig(), tr5)
        bad = DeterministicMockProvider(force_invalid_output=True)
        raw = bad.complete([{"role": "user", "content": "test"}]).content
        try:
            c5.validate_label(raw)
        except OutputValidationError as exc:
            evidence["validation_quarantine"] = {"error_code": exc.code, "message": exc.message, "trace": tr5.events}

        (args.out_dir / "guardrails_evidence.json").write_text(json.dumps(evidence, indent=2))
        print(json.dumps({k: v.get("error_code", "recovered") for k, v in evidence.items()}, indent=2))

    elif args.task == "stretch":
        res = run_topic1_agent_with_fewshot(
            "My account was charged in euros instead of US dollars this month.",
            exemplars,
            provider,
            k=3,
        )
        (args.out_dir / "stretch_agent_trace.json").write_text(json.dumps(res, indent=2))
        print(json.dumps({k: v for k, v in res.items() if k != "trace"}, indent=2))

    elif args.task == "tool_agent":
        res = run_bounded_tool_agent_loop(
            ticket_id="T-DEMO-01",
            ticket_text="My Visa card was charged twice on my latest invoice.",
            exemplars=exemplars,
            test_items=tests,
            provider=provider,
            k=3,
        )
        (args.out_dir / "tool_agent_trace.json").write_text(json.dumps(res, indent=2))
        print(json.dumps({
            "correlation_id": res["correlation_id"],
            "iterations": res["iterations"],
            "tool_calls_executed": res["tool_calls_executed"],
            "terminated_reason": res["terminated_reason"],
            "available_tools": res["available_tools"],
        }, indent=2))


if __name__ == "__main__":
    main()
