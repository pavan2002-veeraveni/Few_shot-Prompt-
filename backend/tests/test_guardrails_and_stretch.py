import pytest

from app.core.agent_stretch import run_topic1_agent_with_fewshot
from app.core.guardrails import (
    CallTimeoutError,
    GuardrailConfig,
    GuardrailController,
    OutputValidationError,
    StepLimitExceededError,
    TokenBudgetExceededError,
    TraceCollector,
    redact_secrets,
)
from app.core.providers import DeterministicMockProvider


def test_guardrail_step_limit():
    tr = TraceCollector()
    ctrl = GuardrailController(GuardrailConfig(step_limit=2), tr)
    ctrl.consume_step()
    ctrl.consume_step()
    with pytest.raises(StepLimitExceededError):
        ctrl.consume_step()
    assert any(e["event_type"] == "step_limit_reached" for e in tr.events)


def test_guardrail_timeout():
    tr = TraceCollector()
    ctrl = GuardrailController(GuardrailConfig(timeout_seconds=0.05), tr)
    slow = DeterministicMockProvider(sleep_seconds=0.2)
    with pytest.raises(CallTimeoutError):
        ctrl.execute_with_timeout_and_retry(lambda: slow.complete([{"role": "user", "content": "hi"}]), "slow")
    assert any(e["event_type"] == "provider_timeout" for e in tr.events)


def test_guardrail_retry_recovers_on_transient_error():
    tr = TraceCollector()
    ctrl = GuardrailController(GuardrailConfig(max_retries=3, base_backoff_seconds=0.01), tr)
    flaky = DeterministicMockProvider(fail_first_n=2)
    comp, retries, _ = ctrl.execute_with_timeout_and_retry(
        lambda: flaky.complete([{"role": "user", "content": "My Visa card was charged twice"}]),
        "flaky",
    )
    assert retries == 2
    assert comp.content in ("billing", "technical", "account", "shipping")
    assert sum(1 for e in tr.events if e["event_type"] == "provider_retry") == 2


def test_guardrail_token_budget_rejection():
    tr = TraceCollector()
    ctrl = GuardrailController(GuardrailConfig(token_budget=100), tr)
    ctrl.check_and_reserve_tokens(60)
    with pytest.raises(TokenBudgetExceededError):
        ctrl.check_and_reserve_tokens(60)
    assert any(e["event_type"] == "budget_rejected" for e in tr.events)


def test_guardrail_output_validation_quarantine():
    tr = TraceCollector()
    ctrl = GuardrailController(GuardrailConfig(), tr)
    with pytest.raises(OutputValidationError):
        ctrl.validate_label("HALLUCINATED_LABEL")
    assert any(e["event_type"] == "output_quarantined" for e in tr.events)


def test_guardrail_secret_redaction():
    safe = redact_secrets({"authorization": "Bearer sk-1234567890abcdef", "note": "key sk-abcdefghijklmnop"})
    assert safe["authorization"] == "[REDACTED]"
    assert "[REDACTED]" in safe["note"]


def test_stretch_topic1_agent_loop(demo_exemplars, mock_provider):
    res = run_topic1_agent_with_fewshot(
        "My account was charged in euros instead of US dollars this month.",
        demo_exemplars,
        mock_provider,
        k=3,
    )
    assert res["few_shot_decision"]["predicted_label"] == "billing"
    assert len(res["trace"]) > 0
