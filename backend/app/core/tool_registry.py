from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable

from pydantic import BaseModel, ConfigDict, Field

from app.core.evaluation import build_fewshot_messages
from app.core.guardrails import GuardrailConfig, GuardrailController, TraceCollector
from app.core.leakage import check_leakage
from app.core.providers import ModelProvider
from app.core.selector import ExemplarRecord, ExemplarSelector


class SideEffectLevel(str, Enum):
    READ_ONLY = "read_only"
    COMPUTE = "compute"
    WRITE_IDEMPOTENT = "write_idempotent"
    WRITE_EXTERNAL = "write_external"


@dataclass(frozen=True)
class ToolDefinition:
    name: str
    description: str
    input_schema: type[BaseModel]
    output_schema: type[BaseModel]
    handler: Callable[[BaseModel], dict[str, Any]]
    required_permissions: frozenset[str] = field(default_factory=frozenset)
    timeout_seconds: float = 5.0
    side_effect: SideEffectLevel = SideEffectLevel.READ_ONLY
    parallel_safe: bool = True

    def to_openai_tool_schema(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.input_schema.model_json_schema(),
            },
        }


class ToolRegistry:
    """Centralized allowlist registry of permitted tools with strict schemas and metadata."""

    def __init__(self) -> None:
        self._tools: dict[str, ToolDefinition] = {}

    def register(self, tool: ToolDefinition) -> None:
        if not tool.name or not tool.name.strip():
            raise ValueError("Tool name must be non-empty.")
        if tool.name in self._tools:
            raise ValueError(f"Tool already registered: {tool.name}")
        self._tools[tool.name] = tool

    def get(self, name: str) -> ToolDefinition | None:
        return self._tools.get(name)

    def list_names(self) -> list[str]:
        return sorted(self._tools.keys())

    def to_openai_tools(self) -> list[dict[str, Any]]:
        return [self._tools[name].to_openai_tool_schema() for name in self.list_names()]


# ---------------------------------------------------------------------------
# Strict Pydantic schemas for approved Topic 8 assessment tools
# ---------------------------------------------------------------------------
class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CheckLeakageInput(_StrictModel):
    exemplar_subset_size: int | None = Field(default=None, ge=1, le=1000)


class CheckLeakageOutput(_StrictModel):
    clean: bool
    exemplar_count: int
    test_count: int
    overlap_count: int


class SelectExemplarsInput(_StrictModel):
    query: str = Field(..., min_length=1, max_length=2000)
    k: int = Field(default=3, ge=0, le=20)
    mode: str = Field(default="dynamic", pattern="^(static|dynamic)$")
    ordering: str = Field(default="original", pattern="^(original|reversed|shuffled)$")
    seed: int = 42


class SelectExemplarsOutput(_StrictModel):
    selected_ids: list[str]
    mode: str
    ordering: str
    count: int


class ClassifyTicketInput(_StrictModel):
    query: str = Field(..., min_length=1, max_length=2000)
    k: int = Field(default=3, ge=0, le=20)
    mode: str = Field(default="dynamic", pattern="^(static|dynamic)$")
    ordering: str = Field(default="original", pattern="^(original|reversed|shuffled)$")
    seed: int = 42


class ClassifyTicketOutput(_StrictModel):
    predicted_label: str
    selected_exemplar_ids: list[str]
    prompt_tokens: int
    completion_tokens: int
    is_mock: bool


class EvaluateShotInput(_StrictModel):
    k: int = Field(..., ge=0, le=20)
    sample_size: int = Field(default=50, ge=1, le=50)
    mode: str = Field(default="dynamic", pattern="^(static|dynamic)$")
    seed: int = 42


class EvaluateShotOutput(_StrictModel):
    shots: int
    evaluated_count: int
    correct_count: int
    accuracy: float
    total_prompt_tokens: int


class RouteTicketInput(_StrictModel):
    ticket_id: str = Field(..., min_length=1, max_length=100)
    label: str = Field(..., pattern="^(billing|technical|account|shipping)$")


class RouteTicketOutput(_StrictModel):
    ticket_id: str
    label: str
    queue: str
    routed: bool


ROUTING_QUEUES: dict[str, str] = {
    "billing": "finance-ops-queue",
    "technical": "sre-tier2-queue",
    "account": "identity-security-queue",
    "shipping": "logistics-fulfillment-queue",
}


def build_assessment_tool_registry(
    exemplars: list[ExemplarRecord],
    test_items: list[dict[str, Any]],
    provider: ModelProvider,
    routed_sink: dict[str, dict[str, Any]] | None = None,
) -> ToolRegistry:
    """Register approved Topic 8 assessment operations reusing core modules."""
    registry = ToolRegistry()
    selector = ExemplarSelector(exemplars, provider)
    sink = routed_sink if routed_sink is not None else {}

    def _handle_leakage(args: CheckLeakageInput) -> dict[str, Any]:
        bank = exemplars[: args.exemplar_subset_size] if args.exemplar_subset_size else exemplars
        rep = check_leakage(
            [{"id": e.id, "input_text": e.input_text} for e in bank],
            test_items,
        )
        return {
            "clean": rep.clean,
            "exemplar_count": rep.exemplar_count,
            "test_count": rep.test_count,
            "overlap_count": rep.overlap_count,
        }

    def _handle_select(args: SelectExemplarsInput) -> dict[str, Any]:
        chosen = selector.select(
            query=args.query, k=args.k, mode=args.mode, ordering=args.ordering, seed=args.seed
        )
        return {
            "selected_ids": [e.id for e in chosen],
            "mode": args.mode,
            "ordering": args.ordering,
            "count": len(chosen),
        }

    def _handle_classify(args: ClassifyTicketInput) -> dict[str, Any]:
        chosen = selector.select(
            query=args.query, k=args.k, mode=args.mode, ordering=args.ordering, seed=args.seed
        )
        messages = build_fewshot_messages(args.query, chosen)
        comp = provider.complete(messages, temperature=0.0)
        ctrl = GuardrailController(GuardrailConfig(), TraceCollector())
        label = ctrl.validate_label(comp.content)
        return {
            "predicted_label": label,
            "selected_exemplar_ids": [e.id for e in chosen],
            "prompt_tokens": comp.prompt_tokens,
            "completion_tokens": comp.completion_tokens,
            "is_mock": comp.is_mock,
        }

    def _handle_evaluate_shot(args: EvaluateShotInput) -> dict[str, Any]:
        subset = test_items[: args.sample_size]
        ctrl = GuardrailController(GuardrailConfig(), TraceCollector())
        correct = 0
        prompt_tokens = 0
        for item in subset:
            chosen = selector.select(
                query=item["input_text"], k=args.k, mode=args.mode, seed=args.seed
            )
            messages = build_fewshot_messages(item["input_text"], chosen)
            comp = provider.complete(messages, temperature=0.0)
            prompt_tokens += comp.prompt_tokens
            label = ctrl.validate_label(comp.content)
            if label == item["expected_label"].strip().lower():
                correct += 1
        acc = round(correct / len(subset), 4) if subset else 0.0
        return {
            "shots": args.k,
            "evaluated_count": len(subset),
            "correct_count": correct,
            "accuracy": acc,
            "total_prompt_tokens": prompt_tokens,
        }

    def _handle_route(args: RouteTicketInput) -> dict[str, Any]:
        queue = ROUTING_QUEUES[args.label]
        record = {
            "ticket_id": args.ticket_id,
            "label": args.label,
            "queue": queue,
            "routed": True,
        }
        sink[args.ticket_id] = record
        return record

    registry.register(
        ToolDefinition(
            name="check_leakage",
            description="Check exact and normalized-hash overlap between exemplar bank and held-out test set.",
            input_schema=CheckLeakageInput,
            output_schema=CheckLeakageOutput,
            handler=_handle_leakage,
            required_permissions=frozenset({"datasets:read"}),
            timeout_seconds=5.0,
            side_effect=SideEffectLevel.READ_ONLY,
            parallel_safe=True,
        )
    )
    registry.register(
        ToolDefinition(
            name="select_exemplars",
            description="Select k static or dynamic nearest-neighbour exemplars with deterministic ordering.",
            input_schema=SelectExemplarsInput,
            output_schema=SelectExemplarsOutput,
            handler=_handle_select,
            required_permissions=frozenset({"exemplars:read"}),
            timeout_seconds=5.0,
            side_effect=SideEffectLevel.READ_ONLY,
            parallel_safe=True,
        )
    )
    registry.register(
        ToolDefinition(
            name="classify_ticket",
            description="Classify a support ticket using few-shot prompting and validated allowlist output.",
            input_schema=ClassifyTicketInput,
            output_schema=ClassifyTicketOutput,
            handler=_handle_classify,
            required_permissions=frozenset({"experiments:run"}),
            timeout_seconds=10.0,
            side_effect=SideEffectLevel.COMPUTE,
            parallel_safe=True,
        )
    )
    registry.register(
        ToolDefinition(
            name="evaluate_single_shot",
            description="Evaluate classification accuracy and prompt tokens for one shot count k.",
            input_schema=EvaluateShotInput,
            output_schema=EvaluateShotOutput,
            handler=_handle_evaluate_shot,
            required_permissions=frozenset({"experiments:run"}),
            timeout_seconds=15.0,
            side_effect=SideEffectLevel.COMPUTE,
            parallel_safe=True,
        )
    )
    registry.register(
        ToolDefinition(
            name="route_ticket",
            description="Idempotently assign a classified support ticket to its operations queue.",
            input_schema=RouteTicketInput,
            output_schema=RouteTicketOutput,
            handler=_handle_route,
            required_permissions=frozenset({"tickets:route"}),
            timeout_seconds=5.0,
            side_effect=SideEffectLevel.WRITE_IDEMPOTENT,
            parallel_safe=False,
        )
    )
    return registry
