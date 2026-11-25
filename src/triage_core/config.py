import os
from dataclasses import dataclass
from pathlib import Path

import yaml
from dotenv import load_dotenv

from triage_core.usage import TokenUsage

_DEFAULTS = Path(__file__).parent / "defaults"


class MissingApiKeyError(RuntimeError):
    """ANTHROPIC_API_KEY is not set and fake mode is off."""


BACKENDS = ("api", "claude-cli")
DEFAULT_BACKEND = "claude-cli"  # Claude Code headless mode (`claude -p`), plan login, no API key


@dataclass(frozen=True)
class Settings:
    api_key: str | None
    fake_llm: bool
    backend: str = DEFAULT_BACKEND  # "api": Messages API, needs ANTHROPIC_API_KEY (opt-in)


def load_settings(env_file: Path | None = None) -> Settings:
    """Load .env and environment.

    The default backend is the Claude Code CLI in headless mode (`claude -p`, logged in with the
    user's plan; any key in the environment is never used). The Messages API is opt-in with
    TRIAGE_LLM_BACKEND=api and then requires ANTHROPIC_API_KEY (unless TRIAGE_FAKE_LLM=1).
    """
    load_dotenv(env_file if env_file is not None else Path(".env"), override=False)
    fake = os.environ.get("TRIAGE_FAKE_LLM", "") == "1"
    backend = os.environ.get("TRIAGE_LLM_BACKEND", DEFAULT_BACKEND).strip() or DEFAULT_BACKEND
    if backend not in BACKENDS:
        raise ValueError(f"TRIAGE_LLM_BACKEND must be one of {BACKENDS}, got {backend!r}")
    key = os.environ.get("ANTHROPIC_API_KEY") or None
    if key is None and not fake and backend == "api":
        raise MissingApiKeyError(
            "TRIAGE_LLM_BACKEND=api needs ANTHROPIC_API_KEY, but it is not set. Put it in .env "
            "(see .env.example), unset TRIAGE_LLM_BACKEND to use the Claude Code CLI (default), "
            "or set TRIAGE_FAKE_LLM=1 to run without the API."
        )
    return Settings(api_key=key, fake_llm=fake, backend=backend)


def _read_yaml(path: Path) -> dict:
    with path.open(encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def load_models(project_dir: Path | None = None) -> dict[str, str]:
    """Alias -> model ID. A models.yaml in the project root overrides core defaults."""
    models = _read_yaml(_DEFAULTS / "models.yaml")
    if project_dir is not None and (project_dir / "models.yaml").is_file():
        models.update(_read_yaml(project_dir / "models.yaml"))
    return models


def load_pricing(project_dir: Path | None = None) -> dict:
    """Model ID -> tiers. A pricing.yaml in the project root replaces core defaults per model."""
    pricing = _read_yaml(_DEFAULTS / "pricing.yaml")
    if project_dir is not None and (project_dir / "pricing.yaml").is_file():
        pricing.update(_read_yaml(project_dir / "pricing.yaml"))
    return pricing


def compute_cost(model: str, usage: TokenUsage, pricing: dict) -> float | None:
    """USD cost of one call, or None when the model has no pricing (never 0)."""
    entry = pricing.get(model)
    if not entry:
        return None
    prompt_tokens = usage.prompt_tokens
    for tier in entry["tiers"]:
        limit = tier["max_prompt_tokens"]
        if limit is None or prompt_tokens <= limit:
            return (
                usage.input_tokens * tier["input"]
                + usage.output_tokens * tier["output"]
                + usage.cache_creation_input_tokens * tier["cache_write"]
                + usage.cache_read_input_tokens * tier["cache_read"]
            ) / 1_000_000
    return None
