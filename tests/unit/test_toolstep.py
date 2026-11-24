from triage_core.llm.client import FakeLLMClient
from triage_core.pipeline import ToolStep


def make_step(prompts, registry, **overrides):
    kwargs = dict(
        name="lookup",
        model="haiku",
        system=[prompts["lookup_system"]],
        user_template=prompts["lookup_user"],
        tools=registry,
    )
    kwargs.update(overrides)
    return ToolStep(**kwargs)


def run(step, fake, ctx=None):
    return step.run(fake, ctx or {}, {"report_text": "IN"}, {})


def test_two_round_trips_collect_calls_and_facts_from_raw_results(
    prompts, registry, tool_use, final_text
):
    fake = FakeLLMClient(
        [
            tool_use("get_match_record", {"game_id": "M1"}, "tu_1"),
            tool_use("get_report_history", {"reporter_id": "U1"}, "tu_2"),
            final_text("The match M1 was clearly a cheat, I am sure."),
        ]
    )
    out, trace = run(make_step(prompts, registry), fake)
    assert len(fake.calls) == 3
    assert [c["tool"] for c in out["calls"]] == ["get_match_record", "get_report_history"]
    raw = registry.execute("get_match_record", {"game_id": "M1"}).result
    assert out["facts"][0] == {
        "tool": "get_match_record",
        "args": {"game_id": "M1"},
        "result": raw,
    }
    assert out["facts"][1]["result"] == {"found": False}
    assert "clearly a cheat" not in str(out["facts"])
    assert trace.tool_calls == out["calls"] and trace.error is None


def test_tool_result_is_sent_back_with_matching_id(prompts, registry, tool_use, final_text):
    fake = FakeLLMClient([tool_use("get_match_record", {"game_id": "M1"}, "tu_9"), final_text()])
    run(make_step(prompts, registry), fake)
    messages = fake.calls[1]["messages"]
    assert messages[-2]["role"] == "assistant"
    assert messages[-2]["content"][0]["id"] == "tu_9"
    block = messages[-1]["content"][0]
    assert messages[-1]["role"] == "user"
    assert block["type"] == "tool_result" and block["tool_use_id"] == "tu_9"
    assert "cheat confirmed" in block["content"] and "is_error" not in block


def test_error_result_is_in_calls_but_not_facts(prompts, registry, tool_use, final_text):
    fake = FakeLLMClient([tool_use("get_match_record", {"game_id": "BOOM"}, "tu_1"), final_text()])
    out, _ = run(make_step(prompts, registry), fake)
    assert out["calls"][0]["is_error"] is True
    assert out["facts"] == []
    assert fake.calls[1]["messages"][-1]["content"][0]["is_error"] is True


def test_exceeding_max_tool_rounds_fails_step(prompts, registry, tool_use):
    fake = FakeLLMClient(
        [
            tool_use("get_match_record", {"game_id": "M1"}, "a"),
            tool_use("get_match_record", {"game_id": "M2"}, "b"),
        ]
    )
    out, trace = run(make_step(prompts, registry, max_tool_rounds=1), fake)
    assert out is None
    assert "max_tool_rounds" in trace.error


def test_calls_use_tools_without_output_format_in_fixed_order(
    prompts, registry, tool_use, final_text
):
    fake = FakeLLMClient([tool_use("get_match_record", {"game_id": "M1"}), final_text()])
    run(make_step(prompts, registry), fake)
    for call in fake.calls:
        assert call["output_format"] is None
        assert [t["name"] for t in call["tools"]] == ["get_match_record", "get_report_history"]


def test_system_is_static_with_cache_control_and_user_has_input_and_context(
    prompts, registry, final_text
):
    fake = FakeLLMClient([final_text()])
    ctx = {"extract": {"category": "cheat"}}
    run(make_step(prompts, registry), fake, ctx)
    call = fake.calls[0]
    assert call["system_blocks"][-1]["cache_control"] == {"type": "ephemeral"}
    assert "IN" not in "".join(b["text"] for b in call["system_blocks"])
    user = call["messages"][0]["content"]
    assert "# 확정 상태" in user and '"category": "cheat"' in user and "IN" in user


def test_trace_sums_usage_over_rounds(prompts, registry, tool_use, final_text):
    from triage_core.usage import TokenUsage

    fake = FakeLLMClient(
        [
            tool_use("get_match_record", {"game_id": "M1"}, usage=TokenUsage(input_tokens=10)),
            final_text(usage=TokenUsage(input_tokens=5, output_tokens=2)),
        ]
    )
    _, trace = run(make_step(prompts, registry), fake)
    assert trace.usage.input_tokens == 15 and trace.usage.output_tokens == 2
    assert len(trace.prompt_hash) == 12
