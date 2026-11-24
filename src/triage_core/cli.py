"""Command line: triage-eval run|report, triage-serve. All commands use ./triage.yaml."""

import argparse
import sys
from pathlib import Path

from triage_core.config import (
    MissingApiKeyError,
    load_models,
    load_pricing,
    load_settings,
)
from triage_core.eval.dataset import DatasetError, dataset_hash, load_cases
from triage_core.eval.graders import load_eval_spec
from triage_core.eval.report import build_report
from triage_core.eval.runlog import RunConfigError, load_run_config
from triage_core.eval.runner import run_eval
from triage_core.llm.client import create_client
from triage_core.project import Project, ProjectError, load_project

_USER_ERRORS = (ProjectError, RunConfigError, DatasetError, MissingApiKeyError, ValueError)


def _fewshot_paths(project: Project, config: dict) -> list[Path]:
    chain = project.chain_factory(dict(config.get("prompt_variant") or {}), config.get("models"))
    return [s.fewshot for s in chain.steps if getattr(s, "fewshot", None) is not None]


def _format_summary(summary: dict) -> str:
    lines = [
        f"Run {summary['run_id']}: {summary['n_cases']} cases x {summary['repeats']} repeat(s)"
    ]
    for task, p in summary["primary"].items():
        mean = "n/a" if p["mean"] is None else f"{p['mean']:.3f}"
        std = "" if p["std"] is None else f" (std {p['std']:.3f})"
        lines.append(f"  {task}.{p['name']}: {mean}{std}")
    metrics = summary["metrics"]
    latency = (metrics.get("latency.mean_s") or {}).get("mean")
    cost = (metrics.get("cost.total_usd") or {}).get("mean")
    lines.append(f"  latency mean: {'n/a' if latency is None else f'{latency:.2f}s'}")
    lines.append(f"  total cost: {'n/a' if cost is None else f'${cost:.4f}'}")
    if summary["failures"]:
        lines.append(f"  failures: {summary['failures']}")
    lines += [f"  warning: {w}" for w in summary["warnings"]]
    return "\n".join(lines)


def _run(args: argparse.Namespace) -> int:
    project = load_project()
    config = load_run_config(args.config)
    settings = load_settings(project.root / ".env")
    client = create_client(
        settings, models=load_models(project.root), pricing=load_pricing(project.root)
    )
    split = (config.get("dataset") or {}).get("split", "test")
    cases = load_cases(
        project.dataset,
        split,
        fewshot_paths=_fewshot_paths(project, config),
        allow_unreviewed=args.allow_unreviewed,
    )
    summary = run_eval(
        config,
        cases,
        project.chain_factory,
        client,
        load_eval_spec(project.eval_spec),
        runs_dir=project.runs_dir,
        dataset_hash=dataset_hash(project.dataset),
        limit=args.limit,
        allow_multi=args.allow_multi,
        custom_metrics=project.custom_metrics,
    )
    print(_format_summary(summary))
    return 0


def _report(args: argparse.Namespace) -> int:
    project = load_project()
    run_ids = [r for r in args.runs.split(",") if r] if args.runs else None
    result = build_report(project.runs_dir, project.report_dir, run_ids)
    print(f"runs: {', '.join(result['runs'])}")
    if result["skipped"]:
        print(f"skipped (no summary): {', '.join(result['skipped'])}")
    print(f"wrote {result['history_csv']}")
    print(f"wrote {result['xlsx']}")
    return 0


def _guarded(handler, args: argparse.Namespace) -> int:
    try:
        return handler(args)
    except _USER_ERRORS as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


def eval_main(argv: list[str] | None = None) -> int:
    """Entry point of `triage-eval`."""
    parser = argparse.ArgumentParser(prog="triage-eval", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="run one Run config")
    run.add_argument("config", help="path to configs/runs/Run-XX.yaml")
    run.add_argument("--allow-multi", action="store_true", help="allow 2+ changed variables")
    run.add_argument("--limit", type=int, default=None, help="debug: only the first N cases")
    run.add_argument("--allow-unreviewed", action="store_true", help="allow unreviewed test labels")
    run.set_defaults(handler=_run)
    report = sub.add_parser("report", help="write history.csv and eval_results.xlsx")
    report.add_argument("--runs", default=None, help="comma separated run ids (default: all)")
    report.set_defaults(handler=_report)
    args = parser.parse_args(argv)
    return _guarded(args.handler, args)


def _serve(args: argparse.Namespace) -> int:
    import uvicorn

    from triage_core.api import create_project_app

    app = create_project_app(load_project())
    # Local only: v0.1 has no authentication (SPEC §5.9).
    uvicorn.run(app, host="127.0.0.1", port=args.port)
    return 0


def serve_main(argv: list[str] | None = None) -> int:
    """Entry point of `triage-serve` (binds 127.0.0.1)."""
    parser = argparse.ArgumentParser(prog="triage-serve", description="Serve the triage backend")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args(argv)
    return _guarded(_serve, args)
