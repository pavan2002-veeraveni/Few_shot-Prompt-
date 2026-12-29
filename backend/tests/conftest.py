import json
from pathlib import Path
import pytest
from app.core.providers import DeterministicMockProvider
from app.core.selector import ExemplarRecord

DATA_DIR = Path(__file__).resolve().parents[2] / "data"


@pytest.fixture
def demo_exemplars() -> list[ExemplarRecord]:
    rows = [json.loads(l) for l in (DATA_DIR / "exemplars.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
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


@pytest.fixture
def demo_test_50() -> list[dict]:
    rows = [json.loads(l) for l in (DATA_DIR / "test_set_50.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    return [{"id": r["id"], "input_text": r["input"], "expected_label": r["output"]} for r in rows]


@pytest.fixture
def mock_provider() -> DeterministicMockProvider:
    return DeterministicMockProvider()
