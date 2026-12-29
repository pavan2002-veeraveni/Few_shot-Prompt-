from pathlib import Path
import pytest
from pydantic import ValidationError

from app.core.evaluation import run_order_effects, run_shot_curve, run_static_vs_dynamic
from app.core.leakage import LeakageDetectedError, check_leakage
from app.core.normalization import content_hash
from app.core.plotting import render_shot_curve_chart
from app.core.selector import ExemplarRecord, ExemplarSelector, apply_ordering
from app.schemas import ExemplarCreate


# Task 1: Exemplar bank
def test_task1_exemplar_bank_success(demo_exemplars):
    assert len(demo_exemplars) == 24
    hashes = {content_hash(e.input_text) for e in demo_exemplars}
    assert len(hashes) == 24
    assert all(e.licence == "CC0-1.0" for e in demo_exemplars)


def test_task1_exemplar_validation_failure():
    with pytest.raises(ValidationError):
        ExemplarCreate(input_text="Valid ticket text", expected_label="invalid_class")


# Task 2: Static vs dynamic
def test_task2_static_vs_dynamic_success(demo_exemplars, demo_test_50, mock_provider):
    res = run_static_vs_dynamic(demo_exemplars, demo_test_50[:20], mock_provider, k=3, seed=42)
    assert res["static"]["evaluated_count"] == 20
    assert res["dynamic"]["evaluated_count"] == 20
    assert res["dynamic"]["accuracy"] >= res["static"]["accuracy"]


def test_task2_selector_invalid_mode_failure(demo_exemplars, mock_provider):
    sel = ExemplarSelector(demo_exemplars, mock_provider)
    with pytest.raises(ValueError, match="Unsupported selection mode"):
        sel.select("test query", k=3, mode="unknown_mode")


# Task 3: Shot curve
def test_task3_shot_curve_success(demo_exemplars, demo_test_50, mock_provider, tmp_path):
    res = run_shot_curve(demo_exemplars, demo_test_50, mock_provider, shot_counts=(0, 1, 3, 5, 8), seed=42)
    assert res["test_set_size"] == 50
    assert [p["shots"] for p in res["curve"]] == [0, 1, 3, 5, 8]
    chart = render_shot_curve_chart(res["curve"], tmp_path / "curve.png")
    assert chart.exists() and chart.stat().st_size > 1000


def test_task3_shot_curve_rejects_fewer_than_50_items(demo_exemplars, demo_test_50, mock_provider):
    with pytest.raises(ValueError, match="at least 50 held-out test items"):
        run_shot_curve(demo_exemplars, demo_test_50[:49], mock_provider)


# Task 4: Order effects
def test_task4_order_effects_success_and_deterministic_shuffle(demo_exemplars, demo_test_50, mock_provider):
    r1 = run_order_effects(demo_exemplars, demo_test_50[:20], mock_provider, k=5, seed=99)
    r2 = run_order_effects(demo_exemplars, demo_test_50[:20], mock_provider, k=5, seed=99)
    assert set(r1["conditions"].keys()) == {"original", "reversed", "shuffled"}
    assert r1["conditions"]["shuffled"]["accuracy"] == r2["conditions"]["shuffled"]["accuracy"]


def test_task4_invalid_ordering_failure(demo_exemplars):
    with pytest.raises(ValueError, match="Unsupported ordering"):
        apply_ordering(demo_exemplars[:3], ordering="random_invalid")


# Task 5: Leakage check
def test_task5_leakage_clean_success(demo_exemplars, demo_test_50):
    rep = check_leakage(
        [{"id": e.id, "input_text": e.input_text} for e in demo_exemplars],
        demo_test_50,
    )
    assert rep.clean is True
    assert rep.overlap_count == 0


def test_task5_leakage_blocks_contaminated_run(demo_exemplars, demo_test_50, mock_provider):
    contaminated = list(demo_test_50[:5]) + [
        {"id": "leaked-1", "input_text": demo_exemplars[0].input_text.upper() + "!!!", "expected_label": "billing"}
    ]
    with pytest.raises(LeakageDetectedError) as exc:
        run_static_vs_dynamic(demo_exemplars, contaminated, mock_provider, k=3)
    assert exc.value.report.overlap_count == 1
