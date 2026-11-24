"""Run config handling: one-variable check, run directory layout, run records."""

import json
import subprocess
import threading
from datetime import UTC, datetime
from importlib import metadata
from pathlib import Path

import yaml

# Config keys that never count as a changed variable (SPEC §7.6), plus the provenance keys that
# build_run_record adds to config.yaml, so a stored parent record can be diffed as a config.
EXCLUDED_KEYS = frozenset(
    {"run_id", "parent", "changed", "description", "concurrency", "repeats"}
    | {"changed_actual", "warnings", "date", "core_version", "git_commit", "prompt_hashes"}
    | {"dataset_hash", "limit", "allow_multi", "llm_backend"}
)


class RunConfigError(ValueError):
    """The Run config breaks a rule (one-variable, dataset comparability, existing run)."""


def load_run_config(path: str | Path) -> dict:
    with Path(path).open(encoding="utf-8") as f:
        config = yaml.safe_load(f) or {}
    if "run_id" not in config:
        raise RunConfigError(f"{path}: run_id is required")
    return config


def _as_dict(value) -> dict:
    return value if isinstance(value, dict) else {}


def change_groups(parent: dict, config: dict) -> list[str]:
    """Changed variable groups between two Run configs (SPEC §7.6).

    Group units: models, params.<key> (max_tokens, effort, ...), prompt_version,
    prompt_variant.<key>, dataset, and any other top-level key. Several changed leaves inside the
    same group (e.g. three models) count as one.
    """
    groups: list[str] = []
    for key in sorted((set(parent) | set(config)) - EXCLUDED_KEYS):
        old, new = parent.get(key), config.get(key)
        if key in ("params", "prompt_variant"):
            old, new = _as_dict(old), _as_dict(new)
            leaves = sorted(set(old) | set(new))
            groups += [f"{key}.{k}" for k in leaves if old.get(k) != new.get(k)]
        elif old != new:
            groups.append(key)
    return groups


def _matches(declared: str, group: str) -> bool:
    return declared == group or group.endswith("." + declared) or declared.startswith(group + ".")


def check_one_variable(
    parent: dict | None, config: dict, *, allow_multi: bool = False
) -> tuple[list[str], list[str]]:
    """Return (changed_actual, warnings). Raises RunConfigError for 2+ changed groups."""
    if parent is None:
        return [], []
    actual = change_groups(parent, config)
    warnings: list[str] = []
    if len(actual) > 1:
        if not allow_multi:
            raise RunConfigError(
                f"{config['run_id']} changes {len(actual)} variable groups vs "
                f"{parent.get('run_id')}: {actual} (use allow_multi to override)"
            )
        warnings.append(f"multiple variable groups changed: {actual}")
    declared = config.get("changed")
    if declared is not None and not any(_matches(str(declared), g) for g in actual):
        warnings.append(f"declared changed={declared!r} but actual diff is {actual}")
    if declared is None and parent is not None:
        warnings.append("`changed` is not declared")
    return actual, warnings


def check_comparable(parent_record: dict, dataset_hash: str) -> None:
    """Refuse comparison against a parent that ran on a different dataset file."""
    parent_hash = parent_record.get("dataset_hash")
    if parent_hash != dataset_hash:
        raise RunConfigError(
            f"dataset hash differs from parent {parent_record.get('run_id')} "
            f"({str(parent_hash)[:12]} vs {dataset_hash[:12]}); runs are not comparable"
        )


def check_same_backend(parent_record: dict, backend: str) -> None:
    """Refuse to compare Runs made through different LLM backends (API vs Claude Code CLI):
    the CLI adds its own base prompt and thinking, so the numbers are not comparable."""
    parent_backend = parent_record.get("llm_backend")
    if parent_backend and parent_backend != backend:
        raise RunConfigError(
            f"parent {parent_record.get('run_id')} ran on backend {parent_backend!r}, this run on "
            f"{backend!r}; runs from different backends are not comparable"
        )


def _git_commit() -> str | None:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "HEAD"], capture_output=True, text=True, timeout=10, check=True
        )
        return out.stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


def _core_version() -> str | None:
    try:
        return metadata.version("triage_core")
    except metadata.PackageNotFoundError:
        return None


def build_run_record(
    config: dict,
    *,
    changed_actual: list[str],
    warnings: list[str],
    prompt_hashes: dict[str, str],
    dataset_hash: str,
    limit: int | None = None,
    allow_multi: bool = False,
    llm_backend: str | None = None,
) -> dict:
    """What config.yaml holds: the used config plus provenance (SPEC §7.8)."""
    return {
        **config,
        "changed_actual": changed_actual,
        "warnings": warnings,
        "date": datetime.now(UTC).isoformat(timespec="seconds"),
        "core_version": _core_version(),
        "git_commit": _git_commit(),
        "prompt_hashes": prompt_hashes,
        "dataset_hash": dataset_hash,
        "limit": limit,
        "allow_multi": allow_multi,
        "llm_backend": llm_backend,
    }


def load_run_record(runs_dir: str | Path, run_id: str) -> dict:
    path = Path(runs_dir) / run_id / "config.yaml"
    if not path.is_file():
        raise RunConfigError(f"no run record at {path}")
    with path.open(encoding="utf-8") as f:
        return yaml.safe_load(f)


class RunWriter:
    """Writes runs/<run_id>/{config.yaml, results.jsonl, summary.json}. Append is thread-safe."""

    def __init__(self, runs_dir: str | Path, run_id: str):
        self.dir = Path(runs_dir) / run_id
        self._lock = threading.Lock()

    def start(self, record: dict) -> None:
        if (self.dir / "results.jsonl").exists():
            raise RunConfigError(f"{self.dir} already has results (resume is not supported)")
        self.dir.mkdir(parents=True, exist_ok=True)
        (self.dir / "config.yaml").write_text(
            yaml.safe_dump(record, allow_unicode=True, sort_keys=False), encoding="utf-8"
        )
        (self.dir / "results.jsonl").write_text("", encoding="utf-8")

    def append(self, result: dict) -> None:
        line = json.dumps(result, ensure_ascii=False, default=str) + "\n"
        with self._lock, (self.dir / "results.jsonl").open("a", encoding="utf-8") as f:
            f.write(line)

    def finish(self, summary: dict) -> None:
        (self.dir / "summary.json").write_text(
            json.dumps(summary, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
        )


def load_results(runs_dir: str | Path, run_id: str) -> list[dict]:
    path = Path(runs_dir) / run_id / "results.jsonl"
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]
