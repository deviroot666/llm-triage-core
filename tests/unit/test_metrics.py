import pytest

from triage_core.eval.metrics import (
    compute_metrics,
    percentile,
    summarize_run,
    within_noise,
)

SPEC = {
    "tasks": {
        "classification": {
            "primary": "category.accuracy",
            "fields": {"category": {"grader": "exact", "path": "extract.category"}},
        },
        "extraction": {
            "primary": "fields.accuracy",
            "fields": {
                "game_id": {"grader": "exact_nullable", "path": "extract.game_id"},
                "content": {"grader": "keywords", "path": "extract.content"},
            },
        },
        "answerability": {
            "primary": "refusal.f1",
            "fields": {"refusal": {"grader": "answer_status"}},
        },
    }
}


def step(name, *, model="haiku", latency=1000.0, cost=0.01, valid=True, cache_read=0):
    usage = {
        "input_tokens": 100,
        "output_tokens": 10,
        "cache_creation_input_tokens": 0,
        "cache_read_input_tokens": cache_read,
    }
    return {
        "step": name,
        "model": model,
        "latency_ms": latency,
        "cost_usd": cost,
        "usage": usage,
        "schema_valid": valid,
    }


def record(case="A", repeat=0, *, correct=True, cost=0.02, status="ok", latency=2000.0, steps=None):
    steps = steps or [step("extract", cost=cost)]
    return {
        "case_id": case,
        "repeat": repeat,
        "predicted": {"status": status},
        "grades": {
            "classification": {"category": {"correct": correct}},
            "extraction": {
                "game_id": {
                    "correct": correct,
                    "expected_null": False,
                    "hallucination": False,
                },
                "content": {"score": 1.0 if correct else 0.0},
            },
            "answerability": {
                "refusal": {
                    "expected": "ok",
                    "predicted": status,
                    "tp": 0,
                    "fp": 0,
                    "fn": 0,
                    "tn": 1,
                }
            },
        },
        "failures": [] if correct else [{"type": "wrong_label", "detail": "x"}],
        "latency_ms": latency,
        "cost_usd": cost,
        "usage": {
            "input_tokens": 100,
            "output_tokens": 10,
            "cache_creation_input_tokens": 0,
            "cache_read_input_tokens": 100,
        },
        "steps": steps,
    }


def test_percentile_interpolates():
    assert percentile([1, 2, 3, 4], 50) == 2.5
    assert percentile([1, 2, 3, 4], 95) == pytest.approx(3.85)
    assert percentile([5], 95) == 5
    assert percentile([], 50) is None


def test_primary_resolution_including_fields_mean():
    out = compute_metrics([record("A"), record("B", correct=False)], SPEC)
    assert out["primary"]["classification"] == {"name": "category.accuracy", "value": 0.5}
    # fields.accuracy = mean of game_id accuracy (0.5) and content mean_score (0.5)
    assert out["primary"]["extraction"]["value"] == 0.5
    assert out["failures"] == {"wrong_label": 1}


def test_latency_cost_cache_and_quality():
    recs = [record("A", latency=1000.0, cost=0.02), record("B", latency=3000.0, cost=0.04)]
    m = compute_metrics(recs, SPEC)["metrics"]
    assert m["latency.mean_s"] == 2.0 and m["latency.p50_s"] == 2.0
    assert m["latency.step.extract.mean_s"] == 1.0
    assert m["cost.total_usd"] == pytest.approx(0.06)
    assert m["cost.avg_per_case_usd"] == pytest.approx(0.03)
    assert m["cost.by_step.extract"] == pytest.approx(0.06)
    assert m["cost.by_model.haiku"] == pytest.approx(0.06)
    assert m["cache.read_ratio"] == pytest.approx(0.5)  # 200 read of 400 prompt tokens
    assert m["quality.schema_valid_rate"] == 1.0 and m["quality.error_rate"] == 0.0


def test_missing_pricing_gives_none_not_zero():
    unpriced = record("A", cost=None, steps=[step("extract", cost=None)])
    unpriced["cost_usd"] = None
    m = compute_metrics([unpriced], SPEC)["metrics"]
    assert m["cost.total_usd"] is None and m["cost.avg_per_case_usd"] is None
    assert m["cost.unknown_records"] == 1
    mixed = compute_metrics([unpriced, record("B", cost=0.02)], SPEC)["metrics"]
    assert mixed["cost.total_usd"] == pytest.approx(0.02) and mixed["cost.unknown_records"] == 1


def test_schema_valid_and_error_rates():
    bad = record("B", status="error", steps=[step("extract", valid=False)])
    m = compute_metrics([record("A"), bad], SPEC)["metrics"]
    assert m["quality.schema_valid_rate"] == 0.5 and m["quality.error_rate"] == 0.5


def test_hallucination_rate_over_expected_null_fields():
    rec = record("A")
    rec["grades"]["extraction"]["game_id"] = {
        "correct": False,
        "expected_null": True,
        "hallucination": True,
    }
    m = compute_metrics([rec, record("B")], SPEC)["metrics"]
    assert m["quality.hallucination_rate"] == 1.0


def test_custom_metrics_are_prefixed():
    m = compute_metrics([record("A")], SPEC, lambda rs: {"consistency": 0.9})["metrics"]
    assert m["custom.consistency"] == 0.9


def test_summarize_run_mean_std_over_repeats():
    recs = [
        record("A", 0, correct=True),
        record("B", 0, correct=True),
        record("A", 1, correct=True),
        record("B", 1, correct=False),
    ]
    summary = summarize_run(recs, SPEC)
    assert summary["repeats"] == 2 and summary["n_cases"] == 2 and summary["n_records"] == 4
    cls = summary["primary"]["classification"]
    assert cls["mean"] == pytest.approx(0.75) and cls["std"] == pytest.approx(0.35355, abs=1e-4)
    assert summary["failures"] == {"wrong_label": 1}
    assert summary["cost_complete"] is True


def test_single_repeat_has_no_std():
    summary = summarize_run([record("A")], SPEC)
    assert summary["primary"]["classification"]["std"] is None


def test_within_noise():
    assert within_noise(0.72, 0.70, 0.03) is True
    assert within_noise(0.80, 0.70, 0.03) is False
    assert within_noise(0.80, 0.70, None) is None
