import pytest
from conftest import Extract, Score

from triage_core.llm.client import FakeLLMClient, LLMResult
from triage_core.pipeline import Chain, LLMStep, ToolStep
from triage_core.usage import TokenUsage

READY_E = {
    "answer_status": "ready",
    "missing_fields": [],
    "follow_up_questions": [],
    "category": "cheat",
    "game_id": "M1",
}
NEED_E = {**READY_E, "answer_status": "need_info", "game_id": None, "missing_fields": ["game_id"]}
READY_S = {
    "answer_status": "ready",
    "missing_fields": [],
    "follow_up_questions": [],
    "priority": "P1",
}


def build(prompts, registry, stop_if=None, **chain_kwargs):
    extract = LLMStep(
        name="extract",
        model="haiku",
        system=[prompts["extract_system"]],
        user_template=prompts["extract_user"],
        output_model=Extract,
    )
    lookup = ToolStep(
        name="lookup",
        model="haiku",
        system=[prompts["lookup_system"]],
        user_template=prompts["lookup_user"],
        tools=registry,
    )
    score = LLMStep(
        name="score",
        model="sonnet",
        system=[prompts["score_system"]],
        user_template=prompts["score_user"],
        output_model=Score,
    )
    return Chain([extract, lookup, score], stop_if=stop_if, **chain_kwargs)


def run(chain, fake, **kwargs):
    return chain.run(fake, {"report_text": "IN"}, {}, **kwargs)


def happy_script(tool_use, final_text):
    return [
        READY_E,
        tool_use("get_match_record", {"game_id": "M1"}),
        final_text(),
        READY_S,
    ]


def test_ctx_flows_between_steps_as_state_and_facts(prompts, registry, tool_use, final_text):
    fake = FakeLLMClient(happy_script(tool_use, final_text))
    result = run(build(prompts, registry), fake)
    assert result.status == "ok" and result.stop_reason is None
    assert set(result.ctx) == {"extract", "lookup", "score"}
    score_user = fake.calls[-1]["messages"][0]["content"]
    assert '"category": "cheat"' in score_user
    assert "# 조회 사실" in score_user and "cheat confirmed" in score_user
    assert [t.step for t in result.traces] == ["extract", "lookup", "score"]


def test_stop_if_need_info_stops_before_lookup(prompts, registry, tool_use, final_text):
    def stop_if(ctx):
        return "need_info" if ctx.get("extract", {}).get("answer_status") == "need_info" else None

    fake = FakeLLMClient([NEED_E])
    result = run(build(prompts, registry, stop_if), fake)
    assert result.status == "need_info" and result.stop_reason == "need_info"
    assert len(fake.calls) == 1 and "lookup" not in result.ctx


def test_stop_if_placed_after_lookup_lets_lookup_run(prompts, registry, tool_use, final_text):
    def stop_if(ctx):
        return "need_info" if "lookup" in ctx and ctx["extract"]["game_id"] is None else None

    fake = FakeLLMClient(
        [NEED_E, tool_use("get_report_history", {"reporter_id": "U"}), final_text()]
    )
    result = run(build(prompts, registry, stop_if), fake)
    assert result.status == "need_info" and "lookup" in result.ctx and "score" not in result.ctx


def test_unknown_stop_reason_maps_to_error_status(prompts, registry):
    fake = FakeLLMClient([READY_E])
    result = run(build(prompts, registry, lambda ctx: "weird"), fake)
    assert result.status == "error" and result.stop_reason == "weird"


def test_schema_failure_marks_chain_error(prompts, registry):
    fake = FakeLLMClient(["not json", "still not json"])
    result = run(build(prompts, registry), fake)
    assert result.status == "error" and result.stop_reason == "schema_error"
    assert result.traces[-1].schema_valid is False and "extract" not in result.ctx


def test_api_exception_is_recorded_as_error(prompts, registry):
    fake = FakeLLMClient([RuntimeError("boom")])
    result = run(build(prompts, registry), fake)
    assert result.status == "error" and result.stop_reason == "api_error"
    assert "boom" in result.traces[-1].error


def test_totals_sum_over_steps_and_cost_none_if_any_unknown(
    prompts, registry, tool_use, final_text
):
    script = [
        LLMResult(
            text="{}",
            parsed_json=READY_E,
            usage=TokenUsage(input_tokens=10),
            cost_usd=0.5,
            latency_ms=100,
        ),
        tool_use("get_match_record", {"game_id": "M1"}, usage=TokenUsage(input_tokens=5)),
        final_text(),
        LLMResult(
            text="{}",
            parsed_json=READY_S,
            usage=TokenUsage(output_tokens=7),
            cost_usd=0.25,
            latency_ms=50,
        ),
    ]
    result = run(build(prompts, registry), FakeLLMClient(script))
    assert result.total_usage.input_tokens == 15 and result.total_usage.output_tokens == 7
    assert result.total_latency_ms == pytest.approx(150)
    assert result.total_cost_usd is None  # tool-step calls have unknown cost


def test_request_ids_are_unique(prompts, registry, tool_use, final_text):
    chain = build(prompts, registry)
    a = run(chain, FakeLLMClient(happy_script(tool_use, final_text)))
    b = run(chain, FakeLLMClient(happy_script(tool_use, final_text)))
    assert a.request_id != b.request_id and len(a.request_id) == 32


def test_params_max_tokens_per_step_and_effort_reach_client(
    prompts, registry, tool_use, final_text
):
    fake = FakeLLMClient(happy_script(tool_use, final_text))
    params = {"max_tokens": {"extract": 111, "score": 333}, "effort": "low"}
    run(build(prompts, registry), fake, params=params)
    assert fake.calls[0]["params"] == {"max_tokens": 111, "effort": "low"}
    assert fake.calls[1]["params"]["max_tokens"] == 1024  # lookup keeps step default
    assert fake.calls[-1]["params"] == {"max_tokens": 333, "effort": "low"}


def cache_script(read):
    usage = TokenUsage(cache_read_input_tokens=read)
    return [LLMResult(text="{}", parsed_json=READY_E, usage=usage)]


@pytest.mark.parametrize(
    "warm, read, prefix, expect_warning",
    [
        (False, 0, 5000, False),  # before warm-up: never warn
        (True, 0, 5000, True),  # warm, no read, long enough prefix
        (True, 0, 100, False),  # prefix below minimum: caching not expected
        (True, 0, None, False),  # prefix length unknown: skip
        (True, 800, 5000, False),  # cache was read
    ],
)
def test_cache_warning_rules(prompts, registry, warm, read, prefix, expect_warning):
    chain = build(
        prompts,
        registry,
        stop_if=lambda ctx: "need_info",
        cache_min_tokens={"haiku": 1024},
        prefix_tokens={} if prefix is None else {"extract": prefix},
    )
    result = run(chain, FakeLLMClient(cache_script(read)), warm=warm)
    assert bool(result.traces[0].cache_warning) is expect_warning
