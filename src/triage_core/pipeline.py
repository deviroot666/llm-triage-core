import json
import logging
import re
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ValidationError

from triage_core.prompts import PromptTemplate, prompt_hash
from triage_core.schemas import to_api_schema, with_reasoning
from triage_core.tools import ToolRegistry
from triage_core.usage import TokenUsage

log = logging.getLogger(__name__)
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
    cache_warning: str | None = None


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


def _static_blocks(texts: list[str]) -> list[dict]:
    blocks = [{"type": "text", "text": t} for t in texts]
    blocks[-1]["cache_control"] = dict(_CACHE)
    return blocks


def _user_text(step, ctx: dict, inputs: dict, run_vars: dict) -> str:
    """Dynamic user message: 확정 상태, 조회 사실, Input, (Reminder), in that order."""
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
    reminder = getattr(step, "reminder", None)
    if run_vars.get("reminder") and reminder is not None:
        parts.append("# Reminder\n" + reminder.read_text(encoding="utf-8").strip())
    return "\n\n".join(parts)


def _static_parts(step: LLMStep, run_vars: dict):
    """Static system texts (SPEC §5.6 order), the output model, and the API output schema."""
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
    return texts, model_cls, output_schema


def build_request(step: LLMStep, ctx: dict, inputs: dict, run_vars: dict) -> Request:
    """Assemble one request in the fixed SPEC §5.6 order (static system, then dynamic user)."""
    texts, model_cls, output_schema = _static_parts(step, run_vars)
    blocks = _static_blocks(texts)
    user_text = _user_text(step, ctx, inputs, run_vars)

    return Request(
        system_blocks=blocks,
        user_text=user_text,
        output_schema=output_schema,
        output_model=model_cls,
        prompt_hash=prompt_hash("\n".join(texts) + "\n" + user_text),
    )


def _clean_block(block: dict) -> dict:
    """Keep only the fields the API accepts when echoing assistant blocks back."""
    if block.get("type") == "tool_use":
        return {k: block[k] for k in ("type", "id", "name", "input")}
    if block.get("type") == "text":
        return {"type": "text", "text": block.get("text", "")}
    return block


@dataclass
class ToolStep:
    """Function-calling step: model picks tools, the app runs them, results go back."""

    name: str
    model: str
    system: list[Path]
    user_template: Path
    tools: ToolRegistry
    max_tool_rounds: int = 3
    context_selector: Callable[[dict, dict], dict] | None = None
    max_tokens: int = 1024

    def run(self, client, ctx: dict, inputs: dict, run_vars: dict, params: dict | None = None):
        """Return ({"calls", "facts"} or None, StepTrace). facts come from raw tool results only."""
        texts = [PromptTemplate.from_file(p).render() for p in self.system]
        system_blocks = _static_blocks(texts)
        tool_defs = self.tools.definitions()
        user_text = _user_text(self, ctx, inputs, run_vars)
        tools_key = json.dumps(tool_defs, sort_keys=True, ensure_ascii=False)
        trace = StepTrace(
            step=self.name,
            model=self.model,
            prompt_hash=prompt_hash("\n".join(texts) + "\n" + user_text + "\n" + tools_key),
            rendered_input=user_text,
        )
        merged = {"max_tokens": self.max_tokens, **(params or {})}
        messages: list[dict] = [{"role": "user", "content": user_text}]
        calls: list[dict] = []
        facts: list[dict] = []
        costs: list[float | None] = []
        for round_no in range(self.max_tool_rounds + 1):
            result = client.create(
                self.model, system_blocks, messages, tools=tool_defs, params=merged
            )
            _accumulate(trace, result)
            costs.append(result.cost_usd)
            if result.stop_reason != "tool_use":
                break
            if round_no == self.max_tool_rounds:
                trace.error = f"max_tool_rounds ({self.max_tool_rounds}) exceeded"
                trace.tool_calls = calls
                trace.cost_usd = _sum_costs(costs)
                return None, trace
            result_blocks = []
            for block in (b for b in result.content_blocks if b.get("type") == "tool_use"):
                args = block.get("input") or {}
                outcome = self.tools.execute(block["name"], args)
                calls.append(
                    {
                        "tool": block["name"],
                        "args": args,
                        "result": outcome.result,
                        "is_error": outcome.is_error,
                    }
                )
                if not outcome.is_error:
                    facts.append({"tool": block["name"], "args": args, "result": outcome.result})
                tool_result = {
                    "type": "tool_result",
                    "tool_use_id": block["id"],
                    "content": json.dumps(outcome.result, ensure_ascii=False),
                }
                if outcome.is_error:
                    tool_result["is_error"] = True
                result_blocks.append(tool_result)
            messages = messages + [
                {"role": "assistant", "content": [_clean_block(b) for b in result.content_blocks]},
                {"role": "user", "content": result_blocks},
            ]
        trace.tool_calls = calls
        trace.cost_usd = _sum_costs(costs)
        return {"calls": calls, "facts": facts}, trace


@dataclass
class ChainResult:
    request_id: str
    status: Literal["ok", "need_info", "unsupported", "error"]
    stop_reason: str | None
    ctx: dict
    traces: list[StepTrace]
    total_usage: TokenUsage
    total_latency_ms: float
    total_cost_usd: float | None


def measure_static_prefix(client, step, run_vars: dict) -> int:
    """Approximate static prefix size (tools + system) in tokens via count_tokens.

    # UNVERIFIED: count_tokens support per model and its exactness vs. the cached prefix.
    """
    if isinstance(step, ToolStep):
        texts = [PromptTemplate.from_file(p).render() for p in step.system]
        tools = step.tools.definitions()
    else:
        texts, _, _ = _static_parts(step, run_vars)
        tools = None
    return client.count_tokens(
        step.model, _static_blocks(texts), [{"role": "user", "content": "."}], tools=tools
    )


def static_prompt_hash(step, run_vars: dict) -> str:
    """Hash of a step's static parts for a Run record: system blocks, user template, and the
    tool definitions (ToolStep) or output schema (LLMStep). Excludes per-case dynamic text."""
    template = step.user_template.read_text(encoding="utf-8")
    if isinstance(step, ToolStep):
        texts = [PromptTemplate.from_file(p).render() for p in step.system]
        extra = json.dumps(step.tools.definitions(), sort_keys=True, ensure_ascii=False)
    else:
        texts, _, schema = _static_parts(step, run_vars)
        extra = json.dumps(schema, sort_keys=True, ensure_ascii=False)
        reminder = getattr(step, "reminder", None)
        if run_vars.get("reminder") and reminder is not None:
            template += "\n" + reminder.read_text(encoding="utf-8")
    return prompt_hash("\n".join(texts) + "\n" + template + "\n" + extra)


def _step_params(params: dict | None, step_name: str) -> dict:
    params = params or {}
    out: dict = {}
    max_tokens = (params.get("max_tokens") or {}).get(step_name)
    if max_tokens is not None:
        out["max_tokens"] = max_tokens
    if params.get("effort"):
        out["effort"] = params["effort"]
    return out


class Chain:
    """Runs steps in order, passing ctx along; stop_if may end the chain after any step.

    stop_if(ctx) -> reason or None. "need_info"/"unsupported" become the chain status,
    any other reason becomes status "error".
    """

    def __init__(
        self,
        steps: list,
        stop_if: Callable[[dict], str | None] | None = None,
        *,
        cache_min_tokens: dict[str, int] | None = None,
        prefix_tokens: dict[str, int] | None = None,
    ):
        self.steps = steps
        self.stop_if = stop_if
        self.cache_min_tokens = cache_min_tokens or {}  # model alias -> min cacheable tokens
        self.prefix_tokens = prefix_tokens or {}  # step name -> measured static prefix tokens

    def measure_prefixes(self, client, run_vars: dict) -> dict[str, int]:
        """Measure each step's static prefix tokens (count_tokens) and keep them for warnings."""
        self.prefix_tokens = {
            s.name: measure_static_prefix(client, s, run_vars) for s in self.steps
        }
        return self.prefix_tokens

    def _cache_warning(self, step, trace: StepTrace, warm: bool) -> str | None:
        if not warm or trace.error:
            return None
        prefix = self.prefix_tokens.get(step.name)
        minimum = self.cache_min_tokens.get(step.model)
        if prefix is None or minimum is None or prefix < minimum:
            return None
        if trace.usage.cache_read_input_tokens > 0:
            return None
        message = (
            f"step {step.name}: no cache read after warm-up "
            f"(prefix ~{prefix} tokens >= min {minimum}); prefix may have changed"
        )
        log.warning(message)
        return message

    def run(
        self,
        client,
        inputs: dict,
        run_vars: dict,
        params: dict | None = None,
        *,
        warm: bool = False,
        initial_ctx: dict | None = None,
    ) -> ChainResult:
        ctx = dict(initial_ctx or {})
        traces: list[StepTrace] = []
        status, stop_reason = "ok", None
        for step in self.steps:
            try:
                output, trace = step.run(
                    client, ctx, inputs, run_vars, params=_step_params(params, step.name)
                )
            except Exception as exc:
                traces.append(
                    StepTrace(
                        step=step.name, model=step.model, error=f"{type(exc).__name__}: {exc}"
                    )
                )
                status, stop_reason = "error", "api_error"
                break
            trace.cache_warning = self._cache_warning(step, trace, warm)
            traces.append(trace)
            if output is None:
                status = "error"
                stop_reason = "schema_error" if trace.schema_valid is False else "step_error"
                break
            ctx[step.name] = output
            reason = self.stop_if(ctx) if self.stop_if else None
            if reason:
                status = reason if reason in ("need_info", "unsupported") else "error"
                stop_reason = reason
                break
        usage = TokenUsage()
        for t in traces:
            usage = TokenUsage(
                usage.input_tokens + t.usage.input_tokens,
                usage.output_tokens + t.usage.output_tokens,
                usage.cache_creation_input_tokens + t.usage.cache_creation_input_tokens,
                usage.cache_read_input_tokens + t.usage.cache_read_input_tokens,
            )
        return ChainResult(
            request_id=uuid.uuid4().hex,
            status=status,
            stop_reason=stop_reason,
            ctx=ctx,
            traces=traces,
            total_usage=usage,
            total_latency_ms=sum(t.latency_ms for t in traces),
            total_cost_usd=_sum_costs([t.cost_usd for t in traces]),
        )
