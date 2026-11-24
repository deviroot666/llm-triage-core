from pathlib import Path

from toy_domain.schemas import Extract, Score
from toy_domain.tools import registry
from triage_core.pipeline import Chain, LLMStep, ToolStep

PROMPTS = Path(__file__).parent / "prompts"
DEFAULT_MODELS = {"extract": "haiku", "lookup": "haiku", "score": "sonnet"}


def _stop_if(ctx: dict) -> str | None:
    """Missing game_id cannot be filled by lookup in this toy domain, so stop after extract."""
    extract = ctx.get("extract")
    if extract and extract["answer_status"] != "ready":
        return extract["answer_status"]
    return None


def build_chain(run_vars: dict, model_overrides: dict | None = None) -> Chain:
    """Contract for triage.yaml `chain_factory`: (run_vars, model_overrides) -> Chain."""
    models = {**DEFAULT_MODELS, **(model_overrides or {})}
    p = PROMPTS
    extract = LLMStep(
        name="extract",
        model=models["extract"],
        system=[p / "extract" / "system.md"],
        rubric={"v1": p / "extract" / "rubric_v1.md"},
        fewshot=p / "extract" / "fewshot.md",
        user_template=p / "extract" / "user.md",
        reminder=p / "extract" / "reminder.md",
        output_model=Extract,
        max_tokens=512,
    )
    lookup = ToolStep(
        name="lookup",
        model=models["lookup"],
        system=[p / "lookup" / "system.md"],
        user_template=p / "lookup" / "user.md",
        tools=registry,
        max_tokens=512,
    )
    score = LLMStep(
        name="score",
        model=models["score"],
        system=[p / "score" / "system.md"],
        rubric={"v1": p / "score" / "rubric_v1.md"},
        fewshot=p / "score" / "fewshot.md",
        user_template=p / "score" / "user.md",
        reminder=p / "score" / "reminder.md",
        output_model=Score,
        max_tokens=1024,
    )
    return Chain([extract, lookup, score], stop_if=_stop_if)
