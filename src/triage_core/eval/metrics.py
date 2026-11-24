"""Run metrics from per-case result records (one record per case and repeat)."""

import statistics
from collections import defaultdict
from collections.abc import Callable
from typing import Any

from triage_core.eval.failures import summarize_failures
from triage_core.eval.graders import aggregate

# The metric standing for a field in a task-level "fields.<metric>" primary.
MAIN_SCORE = {
    "exact": "accuracy",
    "exact_nullable": "accuracy",
    "set": "exact_rate",
    "keywords": "mean_score",
    "ordinal": "exact_rate",
    "answer_status": "f1",
    "tool_calls": "recall",
}


def percentile(values: list[float], q: float) -> float | None:
    """q in [0, 100], linear interpolation."""
    if not values:
        return None
    ordered = sorted(values)
    pos = (len(ordered) - 1) * q / 100
    lo, hi = int(pos), min(int(pos) + 1, len(ordered) - 1)
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (pos - lo)


def _mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def _task_metrics(spec: dict, records: list[dict]) -> tuple[dict, dict, dict]:
    """Return (flat metrics, primary per task, details) for the graded fields."""
    flat: dict[str, Any] = {}
    primary: dict[str, dict] = {}
    details: dict[str, Any] = {"confusion": {}}
    for task, task_spec in spec["tasks"].items():
        field_main: list[float | None] = []
        for name, fs in task_spec.get("fields", {}).items():
            results = [
                r["grades"][task][name] for r in records if name in r["grades"].get(task, {})
            ]
            agg = aggregate(fs["grader"], results) if results else {}
            for metric, value in agg.items():
                if metric == "confusion":
                    details["confusion"][name] = value
                else:
                    flat[f"tasks.{task}.{name}.{metric}"] = value
            field_main.append(agg.get(MAIN_SCORE[fs["grader"]]))
        primary_name = task_spec.get("primary")
        if primary_name:
            key = f"tasks.{task}.{primary_name}"
            if key in flat:
                value = flat[key]
            elif primary_name.startswith("fields."):
                value = _mean([v for v in field_main if v is not None])
            else:
                value = None
            primary[task] = {"name": primary_name, "value": value}
    return flat, primary, details


def _hallucination_rate(records: list[dict]) -> float | None:
    nulls = halluc = 0
    for r in records:
        for fields in r["grades"].values():
            for res in fields.values():
                if res.get("expected_null"):
                    nulls += 1
                    halluc += bool(res["hallucination"])
    return halluc / nulls if nulls else None


def _cost_metrics(records: list[dict]) -> dict[str, Any]:
    known = [r["cost_usd"] for r in records if r["cost_usd"] is not None]
    by_step: dict[str, float] = defaultdict(float)
    by_model: dict[str, float] = defaultdict(float)
    for r in records:
        for s in r["steps"]:
            if s["cost_usd"] is not None:
                by_step[s["step"]] += s["cost_usd"]
                by_model[s["model"]] += s["cost_usd"]
    out: dict[str, Any] = {
        "cost.total_usd": sum(known) if known else None,  # None, never 0, without any known cost
        "cost.avg_per_case_usd": _mean(known),
        "cost.unknown_records": len(records) - len(known),
    }
    out.update({f"cost.by_step.{k}": v for k, v in by_step.items()})
    out.update({f"cost.by_model.{k}": v for k, v in by_model.items()})
    return out


def _latency_metrics(records: list[dict]) -> dict[str, Any]:
    total = [r["latency_ms"] / 1000 for r in records]
    out: dict[str, Any] = {
        "latency.mean_s": _mean(total),
        "latency.p50_s": percentile(total, 50),
        "latency.p95_s": percentile(total, 95),
    }
    per_step: dict[str, list[float]] = defaultdict(list)
    for r in records:
        for s in r["steps"]:
            per_step[s["step"]].append(s["latency_ms"] / 1000)
    for step, values in per_step.items():
        out[f"latency.step.{step}.mean_s"] = _mean(values)
        out[f"latency.step.{step}.p50_s"] = percentile(values, 50)
        out[f"latency.step.{step}.p95_s"] = percentile(values, 95)
    return out


def _usage_metrics(records: list[dict]) -> dict[str, Any]:
    keys = (
        "input_tokens",
        "output_tokens",
        "cache_creation_input_tokens",
        "cache_read_input_tokens",
    )
    totals = {k: sum(r["usage"][k] for r in records) for k in keys}
    prompt = totals["input_tokens"] + totals["cache_creation_input_tokens"]
    prompt += totals["cache_read_input_tokens"]
    out: dict[str, Any] = {f"tokens.{k}": v for k, v in totals.items()}
    out["cache.read_ratio"] = totals["cache_read_input_tokens"] / prompt if prompt else None
    return out


def compute_metrics(
    records: list[dict],
    spec: dict,
    custom_metrics: Callable[[list[dict]], dict[str, float]] | None = None,
) -> dict:
    """Metrics of one set of records (one repeat).

    Returns {"metrics": flat dotted keys -> number|None, "primary": {task: {name, value}},
    "details": {"confusion": {...}}, "failures": {type: count}}.
    """
    flat, primary, details = _task_metrics(spec, records)
    steps = [s for r in records for s in r["steps"] if s["schema_valid"] is not None]
    n = len(records)
    flat["quality.schema_valid_rate"] = (
        sum(1 for s in steps if s["schema_valid"]) / len(steps) if steps else None
    )
    flat["quality.error_rate"] = (
        sum(1 for r in records if r["predicted"]["status"] == "error") / n if n else None
    )
    flat["quality.hallucination_rate"] = _hallucination_rate(records)
    flat.update(_latency_metrics(records))
    flat.update(_cost_metrics(records))
    flat.update(_usage_metrics(records))
    if custom_metrics is not None:
        flat.update({f"custom.{k}": v for k, v in custom_metrics(records).items()})
    return {
        "metrics": flat,
        "primary": primary,
        "details": details,
        "failures": summarize_failures([r["failures"] for r in records]),
    }


def _mean_std(values: list[float | None]) -> dict[str, float | None]:
    nums = [v for v in values if v is not None]
    if len(nums) != len(values) or not nums:
        return {"mean": None, "std": None}  # a repeat without the value: do not average the rest
    return {"mean": sum(nums) / len(nums), "std": statistics.stdev(nums) if len(nums) > 1 else None}


def summarize_run(
    records: list[dict],
    spec: dict,
    *,
    custom_metrics: Callable[[list[dict]], dict[str, float]] | None = None,
) -> dict:
    """Summary over all repeats: mean and sample std per metric (std is None for one repeat)."""
    by_repeat: dict[int, list[dict]] = defaultdict(list)
    for r in records:
        by_repeat[r["repeat"]].append(r)
    per_repeat = [compute_metrics(by_repeat[k], spec, custom_metrics) for k in sorted(by_repeat)]
    keys = {k for p in per_repeat for k in p["metrics"]}
    metrics = {k: _mean_std([p["metrics"].get(k) for p in per_repeat]) for k in sorted(keys)}
    primary: dict[str, dict] = {}
    for task in per_repeat[0]["primary"] if per_repeat else []:
        stats = _mean_std([p["primary"][task]["value"] for p in per_repeat])
        primary[task] = {"name": per_repeat[0]["primary"][task]["name"], **stats}
    pooled = compute_metrics(records, spec) if records else {"details": {}, "failures": {}}
    return {
        "repeats": len(per_repeat),
        "n_records": len(records),
        "n_cases": len({r["case_id"] for r in records}),
        "primary": primary,
        "metrics": metrics,
        "details": pooled["details"],
        "failures": pooled["failures"],
        "cost_complete": metrics.get("cost.unknown_records", {}).get("mean") in (0, 0.0),
    }


def within_noise(value: float | None, baseline_mean: float | None, baseline_std: float | None):
    """True if |value - baseline| <= baseline std; None when it cannot be judged."""
    if value is None or baseline_mean is None or baseline_std is None:
        return None
    return abs(value - baseline_mean) <= baseline_std
