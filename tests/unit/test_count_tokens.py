from types import SimpleNamespace

from triage_core.llm.client import FakeLLMClient, LLMClient
from triage_core.pipeline import Chain, LLMStep, ToolStep, measure_static_prefix

MODELS = {"haiku": "claude-haiku-5-5"}


class CountSdk:
    def __init__(self):
        self.messages = self
        self.calls = []

    def count_tokens(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(input_tokens=321)


def test_client_count_tokens_passes_arguments_and_returns_int():
    sdk = CountSdk()
    client = LLMClient(sdk=sdk, models=MODELS, pricing={})
    tools = [{"name": "t", "description": "d", "input_schema": {"type": "object"}}]
    system = [{"type": "text", "text": "S"}]
    messages = [{"role": "user", "content": "u"}]
    assert client.count_tokens("haiku", system, messages, tools=tools) == 321
    sent = sdk.calls[0]
    assert sent["model"] == "claude-haiku-5-5" and sent["system"] == system
    assert sent["messages"] == messages and sent["tools"] == tools
    client.count_tokens("haiku", system, messages)
    assert "tools" not in sdk.calls[1]


def test_fake_count_tokens_is_deterministic_and_grows_with_content():
    fake = FakeLLMClient()
    short = fake.count_tokens("haiku", [{"type": "text", "text": "a"}], [])
    long = fake.count_tokens("haiku", [{"type": "text", "text": "a" * 400}], [])
    assert long > short >= 1
    assert short == fake.count_tokens("haiku", [{"type": "text", "text": "a"}], [])
    assert len(fake.count_calls) == 3


def make_llm_step(prompts, tmp_path):
    from conftest import Extract

    fewshot = tmp_path / "fs.md"
    fewshot.write_text("\n---\n".join(f"EXAMPLE {i} " + "word " * 50 for i in range(3)), "utf-8")
    return LLMStep(
        name="extract",
        model="haiku",
        system=[prompts["extract_system"]],
        user_template=prompts["extract_user"],
        output_model=Extract,
        fewshot=fewshot,
    )


def test_measure_prefix_grows_with_fewshot_and_ignores_dynamic_input(prompts, tmp_path):
    fake = FakeLLMClient()
    step = make_llm_step(prompts, tmp_path)
    none = measure_static_prefix(fake, step, {"fewshot": 0})
    three = measure_static_prefix(fake, step, {"fewshot": 3})
    assert three > none
    for call in fake.count_calls:
        assert call["messages"] == [{"role": "user", "content": "."}]
        assert call["system_blocks"][-1]["cache_control"] == {"type": "ephemeral"}


def test_measure_prefix_for_toolstep_includes_tool_definitions(prompts, registry):
    fake = FakeLLMClient()
    step = ToolStep(
        name="lookup",
        model="haiku",
        system=[prompts["lookup_system"]],
        user_template=prompts["lookup_user"],
        tools=registry,
    )
    measure_static_prefix(fake, step, {})
    assert fake.count_calls[0]["tools"] == registry.definitions()


def test_chain_measure_prefixes_fills_prefix_tokens_per_step(prompts, registry, tmp_path):
    fake = FakeLLMClient()
    llm = make_llm_step(prompts, tmp_path)
    tool = ToolStep(
        name="lookup",
        model="haiku",
        system=[prompts["lookup_system"]],
        user_template=prompts["lookup_user"],
        tools=registry,
    )
    chain = Chain([llm, tool])
    measured = chain.measure_prefixes(fake, {"fewshot": 3})
    assert set(measured) == {"extract", "lookup"} and chain.prefix_tokens == measured
