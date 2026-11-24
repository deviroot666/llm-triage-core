"""Run a Chain over dataset cases: warm-up first, then parallel threads, results appended live."""

import asyncio
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path

from triage_core.eval.dataset import Case
from triage_core.eval.failures import classify_failures
from triage_core.eval.graders import grade_case
from triage_core.eval.metrics import summarize_run
from triage_core.eval.runlog import (
    RunWriter,
    build_run_record,
    check_comparable,
    check_one_variable,
    check_same_backend,
    load_run_record,
)
from triage_core.pipeline import ChainResult, static_prompt_hash
from triage_core.usage import TokenUsage


def _step_summary(trace) -> dict:
    parsed = trace.parsed if isinstance(trace.parsed, dict) else {}
    return {
        "step": trace.step,
        "model": trace.model,
        "latency_ms": trace.latency_ms,
        "cost_usd": trace.cost_usd,
        "usage": asdict(trace.usage),
        "schema_valid": trace.schema_valid,
        "stop_reason": trace.stop_reason,
        "retries": trace.retries,
        "validation_retries": trace.validation_retries,
        "error": trace.error,
        "tool_calls": len(trace.tool_calls),
        "cache_warning": trace.cache_warning,
        "reasoning": parsed.get("reasoning"),
    }


def build_record(run_id: str, case: Case, repeat: int, result: ChainResult, spec: dict) -> dict:
    """One results.jsonl line: expected, predicted, grades, failures, and a trace summary."""
    predicted = {"status": result.status, "stop_reason": result.stop_reason, "ctx": result.ctx}
    grades = grade_case(spec, case.expected, predicted)
    return {
        "run_id": run_id,
        "case_id": case.id,
        "repeat": repeat,
        "tags": case.tags,
        "expected": case.expected,
        "predicted": predicted,
        "grades": grades,
        "failures": classify_failures(spec, case.expected, predicted, grades),
        "latency_ms": result.total_latency_ms,
        "cost_usd": result.total_cost_usd,
        "usage": asdict(result.total_usage),
        "steps": [_step_summary(t) for t in result.traces],
        "error": None,
    }


def _error_record(run_id: str, case: Case, repeat: int, exc: Exception, spec: dict) -> dict:
    """A case whose run raised outside the chain: recorded as status=error, run continues."""
    result = ChainResult(
        request_id="",
        status="error",
        stop_reason="runner_error",
        ctx={},
        traces=[],
        total_usage=TokenUsage(),
        total_latency_ms=0.0,
        total_cost_usd=None,
    )
    error = f"{type(exc).__name__}: {exc}"
    try:
        record = build_record(run_id, case, repeat, result, spec)
    except Exception:  # grading itself failed (e.g. invalid expected label): keep the run alive
        record = {
            "run_id": run_id,
            "case_id": case.id,
            "repeat": repeat,
            "tags": case.tags,
            "expected": case.expected,
            "predicted": {"status": "error", "stop_reason": "runner_error", "ctx": {}},
            "grades": {},
            "failures": [{"type": "step_error", "detail": "runner_error"}],
            "latency_ms": 0.0,
            "cost_usd": None,
            "usage": asdict(result.total_usage),
            "steps": [],
        }
    record["error"] = error
    return record


async def _run_all(items: list, work: Callable, concurrency: int) -> list[dict]:
    """First item alone (warm-up: creates each step's cache), then the rest in parallel."""
    if not items:
        return []
    records = [await asyncio.to_thread(work, items[0], False)]
    semaphore = asyncio.Semaphore(max(1, concurrency))

    async def one(item):
        async with semaphore:
            return await asyncio.to_thread(work, item, True)

    return records + list(await asyncio.gather(*(one(i) for i in items[1:])))


def run_eval(
    config: dict,
    cases: list[Case],
    chain_factory: Callable,
    client,
    spec: dict,
    *,
    runs_dir: str | Path,
    dataset_hash: str,
    limit: int | None = None,
    allow_multi: bool = False,
    custom_metrics: Callable[[list[dict]], dict[str, float]] | None = None,
) -> dict:
    """Run one Run config end to end and return its summary (also written to summary.json).

    Raises RunConfigError before anything runs if the one-variable rule or the dataset
    comparability check fails, or if the run directory already has results.
    """
    run_id = config["run_id"]
    parent = load_run_record(runs_dir, config["parent"]) if config.get("parent") else None
    changed_actual, warnings = check_one_variable(parent, config, allow_multi=allow_multi)
    backend = getattr(client, "backend_name", type(client).__name__)
    if parent is not None:
        check_comparable(parent, dataset_hash)
        check_same_backend(parent, backend)

    run_vars = dict(config.get("prompt_variant") or {})
    chain = chain_factory(run_vars, config.get("models"))
    selected = cases[:limit] if limit else cases
    if limit:
        warnings.append(f"debug run: limited to the first {limit} case(s)")

    writer = RunWriter(runs_dir, run_id)
    writer.start(
        build_run_record(
            config,
            changed_actual=changed_actual,
            warnings=warnings,
            prompt_hashes={s.name: static_prompt_hash(s, run_vars) for s in chain.steps},
            dataset_hash=dataset_hash,
            limit=limit,
            allow_multi=allow_multi,
            llm_backend=backend,
        )
    )

    def work(item, warm: bool) -> dict:
        case, repeat = item
        try:
            result = chain.run(client, case.input, run_vars, config.get("params"), warm=warm)
            record = build_record(run_id, case, repeat, result, spec)
        except Exception as exc:
            record = _error_record(run_id, case, repeat, exc, spec)
        writer.append(record)
        return record

    items = [(c, rep) for rep in range(int(config.get("repeats", 1))) for c in selected]
    records = asyncio.run(_run_all(items, work, int(config.get("concurrency", 1))))

    summary = summarize_run(records, spec, custom_metrics=custom_metrics)
    summary.update(
        {"run_id": run_id, "changed_actual": changed_actual, "warnings": warnings, "limit": limit}
    )
    writer.finish(summary)
    return summary
