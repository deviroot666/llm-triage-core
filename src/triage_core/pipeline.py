import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ValidationError

from triage_core.prompts import PromptTemplate, prompt_hash
from triage_core.schemas import to_api_schema, with_reasoning
from triage_core.usage import TokenUsage

_CACHE = {"type": "ephemeral"}


@dataclass
class StepTrace:
    step: str
    model: str
    prompt_hash: str = ""
    rendered_input: str = ""
    tool_calls: list[dict] = field(default_factory=list)
    parsed: Any = None
    schema_valid: bool | None = None
    stop_reason: str | None = None
    usage: TokenUsage = field(default_factory=TokenUsage)
    latency_ms: float = 0.0
    cost_usd: float | None = None
    retries: int = 0
    validation_retries: int = 0
    error: str | None = None


@dataclass
class LLMStep:
    """Classification/extraction/scoring step using structured outputs."""

    name: str
    model: str
    system: list[Path]
    user_template: Path
    output_model: type[BaseModel]
    rubric: dict[str, Path] | None = None
    fewshot: Path | None = None
    reminder: Path | None = None
    context_selector: Callable[[dict, dict], dict] | None = None
    max_tokens: int = 1024
    structured_mode: Literal["native", "prompt_json"] = "native"

    def run(self, client, ctx: dict, inputs: dict, run_vars: dict, params: dict | None = None):
        """Return (output dict or None, StepTrace). One re-request on validation failure."""
        request = build_request(self, ctx, inputs, run_vars)
        merged = {"max_tokens": self.max_tokens, **(params or {})}
        messages: list[dict] = [{"role": "user", "content": request.user_text}]
        trace = StepTrace(
            step=self.name,
            model=self.model,
            prompt_hash=request.prompt_hash,
            rendered_input=request.user_text,
        )
        costs: list[float | None] = []
        for attempt in range(2):
            result = client.create(
                self.model,
                request.system_blocks,
                messages,
                output_format=request.output_schema,
                params=merged,
            )
            _accumulate(trace, result)
            costs.append(result.cost_usd)
            parsed, error = _parse(result, request)
            if error is None:
                trace.schema_valid = True
                trace.parsed = parsed.model_dump()
                trace.cost_usd = _sum_costs(costs)
                output = dict(trace.parsed)
                output.pop("reasoning", None)
                return output, trace
            if attempt == 0:
                trace.validation_retries += 1
                messages = messages + [
                    {"role": "assistant", "content": result.text or "(empty)"},
                    {
                        "role": "user",
                        "content": f"Your previous output was invalid: {error}. "
                        "Return corrected JSON only.",
                    },
                ]
            else:
                trace.schema_valid = False
                trace.error = error
        trace.cost_usd = _sum_costs(costs)
        return None, trace


@dataclass
class Request:
    system_blocks: list[dict]
    user_text: str
    output_schema: dict | None
    output_model: type[BaseModel]
    prompt_hash: str


def _accumulate(trace: StepTrace, result) -> None:
    u, r = trace.usage, result.usage
    trace.usage = TokenUsage(
        input_tokens=u.input_tokens + r.input_tokens,
        output_tokens=u.output_tokens + r.output_tokens,
        cache_creation_input_tokens=u.cache_creation_input_tokens + r.cache_creation_input_tokens,
        cache_read_input_tokens=u.cache_read_input_tokens + r.cache_read_input_tokens,
    )
    trace.latency_ms += result.latency_ms
    trace.retries += result.retries
    trace.stop_reason = result.stop_reason


def _sum_costs(costs: list[float | None]) -> float | None:
    return None if any(c is None for c in costs) else sum(costs)


def _extract_json(text: str) -> Any:
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start == -1 or end == -1:
        raise ValueError("no JSON object found in response")
    return json.loads(cleaned[start : end + 1])


def _parse(result, request: Request):
    try:
        raw = (
            result.parsed_json if request.output_schema is not None else _extract_json(result.text)
        )
        if raw is None:
            raise ValueError("response was not valid JSON")
        return request.output_model.model_validate(raw), None
    except (ValueError, ValidationError) as exc:
        return None, str(exc).replace("\n", " ")


def _split_ctx(ctx: dict) -> tuple[dict, list]:
    confirmed, facts = {}, []
    for name, value in ctx.items():
        if isinstance(value, dict) and "facts" in value and "calls" in value:
            facts.extend(value["facts"])
        else:
            confirmed[name] = value
    return confirmed, facts


def _fewshot_text(path: Path, n: int) -> str | None:
    if n <= 0:
        return None
    examples = [
        e.strip()
        for e in re.split(r"^---\s*$", path.read_text(encoding="utf-8"), flags=re.MULTILINE)
        if e.strip()
    ]
    return "# Examples\n" + "\n\n---\n\n".join(examples[:n])


def build_request(step: LLMStep, ctx: dict, inputs: dict, run_vars: dict) -> Request:
    """Assemble one request in the fixed SPEC §5.6 order (static system, then dynamic user)."""
    texts = [PromptTemplate.from_file(p).render() for p in step.system]

    rubric_name = run_vars.get("rubric")
    if step.rubric and rubric_name:
        if rubric_name not in step.rubric:
            raise ValueError(f"unknown rubric variant {rubric_name!r} for step {step.name}")
        texts.append(step.rubric[rubric_name].read_text(encoding="utf-8"))

    if step.fewshot is not None:
        shots = _fewshot_text(step.fewshot, int(run_vars.get("fewshot", 0)))
        if shots:
            texts.append(shots)

    model_cls = with_reasoning(step.output_model) if run_vars.get("cot") else step.output_model
    schema = to_api_schema(model_cls)
    mode = run_vars.get("structured_mode", step.structured_mode)
    if mode == "prompt_json":
        texts.append(
            "# Output JSON\nRespond with a single JSON object that matches this JSON Schema "
            "and nothing else:\n" + json.dumps(schema, ensure_ascii=False)
        )
        output_schema = None
    else:
        output_schema = schema

    blocks = [{"type": "text", "text": t} for t in texts]
    blocks[-1]["cache_control"] = dict(_CACHE)

    template_vars = dict(inputs)
    if run_vars.get("context", "full") == "selected" and step.context_selector:
        selected = dict(step.context_selector(ctx, run_vars))
        confirmed = selected.pop("confirmed", {})
        facts = selected.pop("facts", [])
        template_vars.update(selected)
    else:
        confirmed, facts = _split_ctx(ctx)

    parts = []
    if confirmed:
        parts.append("# 확정 상태\n" + json.dumps(confirmed, ensure_ascii=False, indent=2))
    if facts:
        lines = [json.dumps(f, ensure_ascii=False) for f in facts]
        parts.append("# 조회 사실\n" + "\n".join(lines))
    parts.append(PromptTemplate.from_file(step.user_template).render(**template_vars).strip())
    if run_vars.get("reminder") and step.reminder is not None:
        parts.append("# Reminder\n" + step.reminder.read_text(encoding="utf-8").strip())
    user_text = "\n\n".join(parts)

    return Request(
        system_blocks=blocks,
        user_text=user_text,
        output_schema=output_schema,
        output_model=model_cls,
        prompt_hash=prompt_hash("\n".join(texts) + "\n" + user_text),
    )
