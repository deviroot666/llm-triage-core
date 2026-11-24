import anthropic
import httpx
import pytest
from anthropic.types import Message, TextBlock, Usage

from triage_core.config import Settings, load_pricing
from triage_core.llm.client import (
    AsyncLLMClient,
    FakeLLMClient,
    LLMClient,
    LLMResult,
    create_client,
)

MODELS = {"haiku": "claude-haiku-5-5", "sonnet": "claude-sonnet-5-5"}
PRICING = load_pricing()
SCHEMA = {
    "type": "object",
    "properties": {
        "answer_status": {"type": "string", "enum": ["ready", "need_info"]},
        "game_id": {"anyOf": [{"type": "string"}, {"type": "null"}]},
        "tags": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["answer_status", "game_id", "tags"],
    "additionalProperties": False,
}


def make_message(text="ok", stop_reason="end_turn", model="claude-haiku-5-5", **usage):
    return Message(
        id="msg_1",
        type="message",
        role="assistant",
        model=model,
        content=[TextBlock(type="text", text=text, citations=None)],
        stop_reason=stop_reason,
        stop_sequence=None,
        usage=Usage(**{"input_tokens": 10, "output_tokens": 5, **usage}),
    )


def status_error(cls, status):
    request = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    response = httpx.Response(status, request=request)
    return cls("error", response=response, body=None)


class FakeSdk:
    """Stands in for anthropic.Anthropic at the network boundary; records kwargs."""

    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.calls = []
        self.messages = self

    def create(self, **kwargs):
        self.calls.append(kwargs)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


class FakeAsyncSdk(FakeSdk):
    async def create(self, **kwargs):
        return FakeSdk.create(self, **kwargs)


def client(outcomes, sleeps=None):
    sdk = FakeSdk(outcomes)
    sleep = sleeps.append if sleeps is not None else (lambda s: None)
    return LLMClient(sdk=sdk, models=MODELS, pricing=PRICING, sleep=sleep), sdk


def test_system_and_user_stay_separate_and_no_temperature():
    c, sdk = client([make_message()])
    system = [{"type": "text", "text": "SYS", "cache_control": {"type": "ephemeral"}}]
    messages = [{"role": "user", "content": "hi"}]
    c.create("haiku", system, messages, params={"max_tokens": 256})
    sent = sdk.calls[0]
    assert sent["system"] == system and sent["messages"] == messages
    assert sent["max_tokens"] == 256 and sent["model"] == "claude-haiku-5-5"
    assert "temperature" not in sent


def test_output_format_goes_to_output_config_and_json_is_parsed():
    c, sdk = client([make_message(text='{"answer_status":"ready","game_id":null,"tags":[]}')])
    result = c.create("haiku", [], [], output_format=SCHEMA, params={"max_tokens": 64})
    assert sdk.calls[0]["output_config"] == {"format": {"type": "json_schema", "schema": SCHEMA}}
    assert result.parsed_json == {"answer_status": "ready", "game_id": None, "tags": []}


def test_effort_is_sent_only_when_given():
    c, sdk = client([make_message(), make_message()])
    c.create("haiku", [], [], params={"max_tokens": 8})
    c.create("haiku", [], [], params={"max_tokens": 8, "effort": "low"})
    assert "output_config" not in sdk.calls[0]
    assert sdk.calls[1]["output_config"] == {"effort": "low"}


def test_stop_sequences_and_tools_are_forwarded():
    c, sdk = client([make_message()])
    tools = [{"name": "t", "description": "d", "input_schema": {"type": "object"}}]
    c.create(
        "haiku",
        [],
        [],
        tools=tools,
        tool_choice={"type": "auto"},
        params={"max_tokens": 8, "stop_sequences": ["END"]},
    )
    sent = sdk.calls[0]
    assert sent["tools"] == tools and sent["tool_choice"] == {"type": "auto"}
    assert sent["stop_sequences"] == ["END"]


def test_usage_cost_and_metadata_are_recorded():
    c, _ = client(
        [
            make_message(
                model="claude-sonnet-5-5",
                input_tokens=1000,
                output_tokens=500,
                cache_creation_input_tokens=2000,
                cache_read_input_tokens=None,
            )
        ]
    )
    result = c.create("sonnet", [], [], params={"max_tokens": 8})
    assert result.usage.cache_read_input_tokens == 0
    assert result.usage.cache_creation_input_tokens == 2000
    assert result.cost_usd == pytest.approx((1000 * 2.0 + 500 * 10.0 + 2000 * 2.5) / 1e6)
    assert result.latency_ms >= 0 and result.retries == 0
    assert result.model == "claude-sonnet-5-5" and result.text == "ok"


def test_unknown_model_cost_is_none():
    c, _ = client([make_message(model="claude-other")])
    result = c.create("claude-other", [], [], params={"max_tokens": 8})
    assert result.cost_usd is None


def test_non_normal_stop_reason_is_flagged():
    c, _ = client([make_message(stop_reason="max_tokens"), make_message(stop_reason="end_turn")])
    assert c.create("haiku", [], [], params={"max_tokens": 8}).abnormal is True
    assert c.create("haiku", [], [], params={"max_tokens": 8}).abnormal is False


def test_retries_rate_limit_with_exponential_backoff():
    sleeps = []
    c, sdk = client(
        [
            status_error(anthropic.RateLimitError, 429),
            status_error(anthropic.APIStatusError, 529),
            make_message(),
        ],
        sleeps,
    )
    result = c.create("haiku", [], [], params={"max_tokens": 8})
    assert result.retries == 2 and sleeps == [1, 2] and len(sdk.calls) == 3


def test_gives_up_after_four_retries():
    errors = [status_error(anthropic.RateLimitError, 429) for _ in range(5)]
    c, sdk = client(errors)
    with pytest.raises(anthropic.RateLimitError):
        c.create("haiku", [], [], params={"max_tokens": 8})
    assert len(sdk.calls) == 5


def test_non_retryable_error_is_raised_immediately():
    c, sdk = client([status_error(anthropic.BadRequestError, 400)])
    with pytest.raises(anthropic.BadRequestError):
        c.create("haiku", [], [], params={"max_tokens": 8})
    assert len(sdk.calls) == 1


async def test_async_client_returns_result():
    sdk = FakeAsyncSdk([make_message(text="async ok")])
    c = AsyncLLMClient(sdk=sdk, models=MODELS, pricing=PRICING)
    result = await c.create("haiku", [], [], params={"max_tokens": 8})
    assert result.text == "async ok"


def test_fake_returns_scripted_responses_in_order_and_records_calls():
    fake = FakeLLMClient(["first", {"answer_status": "ready"}])
    r1 = fake.create("haiku", [], [{"role": "user", "content": "a"}], params={"max_tokens": 8})
    r2 = fake.create("haiku", [], [], output_format=SCHEMA, params={"max_tokens": 8})
    assert r1.text == "first"
    assert r2.parsed_json == {"answer_status": "ready"}
    assert len(fake.calls) == 2 and fake.calls[0]["messages"][0]["content"] == "a"


def test_fake_without_script_stubs_from_schema():
    fake = FakeLLMClient()
    result = fake.create("haiku", [], [], output_format=SCHEMA, params={"max_tokens": 8})
    assert result.parsed_json == {"answer_status": "ready", "game_id": None, "tags": []}


def test_fake_raises_scripted_exception():
    fake = FakeLLMClient([RuntimeError("boom")])
    with pytest.raises(RuntimeError):
        fake.create("haiku", [], [], params={"max_tokens": 8})


async def test_fake_supports_async():
    result = await FakeLLMClient(["x"]).acreate("haiku", [], [], params={"max_tokens": 8})
    assert isinstance(result, LLMResult) and result.text == "x"


def test_create_client_returns_fake_in_fake_mode():
    assert isinstance(create_client(Settings(api_key=None, fake_llm=True)), FakeLLMClient)
