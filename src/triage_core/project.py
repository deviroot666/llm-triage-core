"""Topic repo contract: triage.yaml (SPEC §5.10)."""

import importlib
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import yaml


class ProjectError(ValueError):
    """triage.yaml is missing, incomplete, or points at something that cannot be imported."""


@dataclass
class Project:
    root: Path
    name: str
    chain_factory: Callable
    eval_spec: Path
    dataset: Path
    dataset_version: str
    runs_dir: Path
    configs_dir: Path
    report_dir: Path
    custom_metrics: Callable | None = None
    default_run_vars: dict = field(default_factory=dict)


def _import_ref(ref: str, what: str) -> Callable:
    """Resolve 'package.module:attr' to the attribute."""
    module_name, sep, attr = ref.partition(":")
    if not sep or not module_name or not attr:
        raise ProjectError(f"{what}: expected 'module:function', got {ref!r}")
    try:
        return getattr(importlib.import_module(module_name), attr)
    except (ImportError, AttributeError) as exc:
        raise ProjectError(f"{what}: cannot import {ref!r} ({type(exc).__name__}: {exc})") from exc


def load_project(root: str | Path | None = None) -> Project:
    """Load <root>/triage.yaml (root defaults to the current directory).

    The root is put on sys.path so `chain_factory: domain.chain:build_chain` imports from the
    topic repo. Relative paths in triage.yaml are resolved against the root.
    """
    root = Path(root) if root is not None else Path.cwd()
    root = root.resolve()
    path = root / "triage.yaml"
    if not path.is_file():
        raise ProjectError(f"no triage.yaml in {root}")
    with path.open(encoding="utf-8") as f:
        raw = yaml.safe_load(f) or {}
    for key in ("name", "chain_factory", "eval_spec", "dataset"):
        if key not in raw:
            raise ProjectError(f"{path}: `{key}` is required")
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    custom = raw.get("custom_metrics")
    return Project(
        root=root,
        name=raw["name"],
        chain_factory=_import_ref(raw["chain_factory"], "chain_factory"),
        eval_spec=root / raw["eval_spec"],
        dataset=root / raw["dataset"],
        dataset_version=str(raw.get("dataset_version", "")),
        runs_dir=root / raw.get("runs_dir", "runs"),
        configs_dir=root / raw.get("configs_dir", "configs/runs"),
        report_dir=root / raw.get("report_dir", "reports"),
        custom_metrics=_import_ref(custom, "custom_metrics") if custom else None,
        default_run_vars=dict(raw.get("default_run_vars") or {}),
    )
