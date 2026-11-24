import asyncio
import json
import time
from dataclasses import dataclass, field
from typing import Any

import anthropic

from triage_core.config import Settings, compute_cost, load_models, load_pricing
from triage_core.usage import TokenUsage

NORMAL_STOP_REASONS = {"end_turn", "tool_use", "stop_sequence"}
MAX_RETRIES = 4


@dataclass
class LLMResult:
    content_blocks: list[dict] = field(default_factory=list)
    text: str = ""
    parsed_json: Any = None
    stop_reason: str | None = None
    usage: TokenUsage = field(default_factory=TokenUsage)
    latency_ms: float = 0.0
    cost_usd: float | None = None
    model: str = ""
    retries: int = 0

    @property
    def abnormal(self) -> bool:
        """True when generation did not end normally (max_tokens, refusal, ...)."""
        return self.stop_reason not in NORMAL_STOP_REASONS


def _build_kwargs(model_id, system_blocks, messages, tools, tool_choice, output_format, params):
    params = dict(params or {})
    kwargs: dict[str, Any] = {
        "model": model_id,
        "max_tokens": params.get("max_tokens", 1024),
        "system": system_blocks,
        "messages": messages,
    }
    if params.get("stop_sequences"):
        kwargs["stop_sequences"] = params["stop_sequences"]
    if tools:
        kwargs["tools"] = tools
    if tool_choice:
        kwargs["tool_choice"] = tool_choice
    output_config: dict[str, Any] = {}
    if output_format is not None:
        output_config["format"] = {"type": "json_schema", "schema": output_format}
    if params.get("effort"):
        output_config["effort"] = params["effort"]
    if output_config:
        kwargs["output_config"] = output_config
    return kwargs


def _is_retryable(exc: Exception) -> bool:
    if isinstance(exc, anthropic.RateLimitError | anthropic.APIConnectionError):
        return True
    return isinstance(exc, anthropic.APIStatusError) and exc.status_code in (429, 529)


def _to_result(response, *, parse_json, latency_ms, retries, pricing) -> LLMResult:
    blocks = [b.model_dump() for b in response.content]
    text = "".join(b.get("text", "") for b in blocks if b.get("type") == "text")
    u = response.usage
    usage = TokenUsage(
        input_tokens=u.input_tokens or 0,
        output_tokens=u.output_tokens or 0,
        cache_creation_input_tokens=u.cache_creation_input_tokens or 0,
        cache_read_input_tokens=u.cache_read_input_tokens or 0,
    )
    parsed = None
    if parse_json and text:
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            parsed = None
    return LLMResult(
        content_blocks=blocks,
        text=text,
        parsed_json=parsed,
        stop_reason=response.stop_reason,
        usage=usage,
        latency_ms=latency_ms,
        cost_usd=compute_cost(response.model, usage, pricing),
        model=response.model,
        retries=retries,
    )


class LLMClient:
    """Sync Claude client: model aliases, retries, usage/cost/latency recording."""

    def __init__(self, sdk=None, *, api_key=None, models=None, pricing=None, sleep=time.sleep):
        self._sdk = sdk if sdk is not None else anthropic.Anthropic(api_key=api_key)
        self.models = models if models is not None else load_models()
        self.pricing = pricing if pricing is not None else load_pricing()
        self._sleep = sleep

    def create(
        self,
        model,
        system_blocks,
        messages,
        *,
        tools=None,
        tool_choice=None,
        output_format=None,
        params=None,
    ) -> LLMResult:
        model_id = self.models.get(model, model)
        kwargs = _build_kwargs(
            model_id, system_blocks, messages, tools, tool_choice, output_format, params
        )
        retries = 0
        start = time.perf_counter()
        while True:
            try:
                response = self._sdk.messages.create(**kwargs)
                break
            except Exception as exc:
                if not _is_retryable(exc) or retries >= MAX_RETRIES:
                    raise
                self._sleep(2**retries)
                retries += 1
        latency_ms = (time.perf_counter() - start) * 1000
        return _to_result(
            response,
            parse_json=output_format is not None,
            latency_ms=latency_ms,
            retries=retries,
            pricing=self.pricing,
        )


class AsyncLLMClient:
    """Async variant of LLMClient."""

    def __init__(self, sdk=None, *, api_key=None, models=None, pricing=None, sleep=asyncio.sleep):
        self._sdk = sdk if sdk is not None else anthropic.AsyncAnthropic(api_key=api_key)
        self.models = models if models is not None else load_models()
        self.pricing = pricing if pricing is not None else load_pricing()
        self._sleep = sleep

    async def create(
        self,
        model,
        system_blocks,
        messages,
        *,
        tools=None,
        tool_choice=None,
        output_format=None,
        params=None,
    ) -> LLMResult:
        model_id = self.models.get(model, model)
        kwargs = _build_kwargs(
            model_id, system_blocks, messages, tools, tool_choice, output_format, params
        )
        retries = 0
        start = time.perf_counter()
        while True:
            try:
                response = await self._sdk.messages.create(**kwargs)
                break
            except Exception as exc:
                if not _is_retryable(exc) or retries >= MAX_RETRIES:
                    raise
                await self._sleep(2**retries)
                retries += 1
        latency_ms = (time.perf_counter() - start) * 1000
        return _to_result(
            response,
            parse_json=output_format is not None,
            latency_ms=latency_ms,
            retries=retries,
            pricing=self.pricing,
        )


def _stub_from_schema(schema: dict) -> Any:
    if "enum" in schema:
        return schema["enum"][0]
    if "anyOf" in schema:
        options = schema["anyOf"]
        if any(o.get("type") == "null" for o in options):
            return None
        return _stub_from_schema(options[0])
    kind = schema.get("type")
    if kind == "object":
        return {k: _stub_from_schema(v) for k, v in schema.get("properties", {}).items()}
    return {
        "array": [],
        "string": "",
        "integer": 0,
        "number": 0.0,
        "boolean": False,
        "null": None,
    }.get(kind)


class FakeLLMClient:
    """Scripted client for tests/offline use. No script -> stub built from the output schema."""

    def __init__(self, script=None, *, models=None):
        self.script = list(script) if script is not None else None
        self.models = models if models is not None else load_models()
        self.calls: list[dict] = []

    def create(
        self,
        model,
        system_blocks,
        messages,
        *,
        tools=None,
        tool_choice=None,
        output_format=None,
        params=None,
    ) -> LLMResult:
        self.calls.append(
            {
                "model": model,
                "system_blocks": system_blocks,
                "messages": messages,
                "tools": tools,
                "tool_choice": tool_choice,
                "output_format": output_format,
                "params": params,
            }
        )
        item: Any
        if self.script:
            item = self.script.pop(0)
        elif output_format is not None:
            item = _stub_from_schema(output_format)
        else:
            item = ""
        if isinstance(item, Exception):
            raise item
        if isinstance(item, LLMResult):
            return item
        if isinstance(item, str):
            return LLMResult(
                text=item,
                content_blocks=[{"type": "text", "text": item}],
                stop_reason="end_turn",
                model=self.models.get(model, model),
            )
        text = json.dumps(item, ensure_ascii=False)
        return LLMResult(
            text=text,
            content_blocks=[{"type": "text", "text": text}],
            parsed_json=item,
            stop_reason="end_turn",
            model=self.models.get(model, model),
        )

    async def acreate(self, *args, **kwargs) -> LLMResult:
        return self.create(*args, **kwargs)


def create_client(settings: Settings, *, models=None, pricing=None):
    """Return FakeLLMClient in fake mode, else a real LLMClient."""
    if settings.fake_llm:
        return FakeLLMClient(models=models)
    return LLMClient(api_key=settings.api_key, models=models, pricing=pricing)
