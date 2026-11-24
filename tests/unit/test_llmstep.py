import pytest
from jinja2 import UndefinedError

from triage_core.llm.client import FakeLLMClient
from triage_core.pipeline import LLMStep, build_request
from triage_core.schemas import BaseExtraction


class Out(BaseExtraction):
    category: str | None = None


READY = {
    "answer_status": "ready",
    "missing_fields": [],
    "follow_up_questions": [],
    "category": "cheat",
}


@pytest.fixture
def files(tmp_path):
    def write(name, text):
        path = tmp_path / name
        path.write_text(text, encoding="utf-8")
        return path

    return {
        "system": write("system.md", "# Task\nSTATIC-TASK\n# Context\nc\n"),
        "system2": write("system2.md", "# Constraints\nSTATIC-CONSTRAINTS\n"),
        "rubric_v1": write("rubric_v1.md", "# Rubric\nRUBRIC-V1\n"),
        "rubric_v2": write("rubric_v2.md", "# Rubric\nRUBRIC-V2\n"),
        "fewshot": write("fewshot.md", "EX-ONE\n---\nEX-TWO\n---\nEX-THREE\n"),
        "user": write("user.md", "# Input\n{{ report_text }}\n"),
        "reminder": write("reminder.md", "REMIND-ME\n"),
    }


def make_step(files, **overrides):
    kwargs = dict(
        name="extract",
        model="haiku",
        system=[files["system"], files["system2"]],
        rubric={"v1": files["rubric_v1"], "v2": files["rubric_v2"]},
        fewshot=files["fewshot"],
        user_template=files["user"],
        output_model=Out,
        reminder=files["reminder"],
    )
    kwargs.update(overrides)
    return LLMStep(**kwargs)


def texts(request):
    return [b["text"] for b in request.system_blocks]


def test_system_and_user_are_separate_and_dynamic_input_stays_out_of_system(files):
    req = build_request(make_step(files), {}, {"report_text": "DYNAMIC-INPUT"}, {})
    assert "DYNAMIC-INPUT" not in "".join(texts(req))
    assert "DYNAMIC-INPUT" in req.user_text
    assert req.system_blocks[0]["text"].startswith("# Task")


def test_static_block_order_and_cache_control_on_last_block_only(files):
    run_vars = {"rubric": "v1", "fewshot": 2}
    req = build_request(make_step(files), {}, {"report_text": "x"}, run_vars)
    joined = texts(req)
    assert "STATIC-TASK" in joined[0] and "STATIC-CONSTRAINTS" in joined[1]
    assert "RUBRIC-V1" in joined[2] and "EX-ONE" in joined[3]
    assert [b.get("cache_control") for b in req.system_blocks] == [
        None,
        None,
        None,
        {"type": "ephemeral"},
    ]


def test_fewshot_zero_excludes_block_and_n_takes_first_n(files):
    zero = build_request(make_step(files), {}, {"report_text": "x"}, {"fewshot": 0})
    assert not any("EX-ONE" in t for t in texts(zero))
    two = build_request(make_step(files), {}, {"report_text": "x"}, {"fewshot": 2})
    text = "".join(texts(two))
    assert "EX-ONE" in text and "EX-TWO" in text and "EX-THREE" not in text


def test_rubric_variant_selection_and_unknown_variant(files):
    req = build_request(make_step(files), {}, {"report_text": "x"}, {"rubric": "v2"})
    assert any("RUBRIC-V2" in t for t in texts(req))
    assert not any("RUBRIC-V1" in t for t in texts(req))
    with pytest.raises(ValueError):
        build_request(make_step(files), {}, {"report_text": "x"}, {"rubric": "v9"})


def test_static_system_templates_cannot_use_variables(files):
    bad = files["system"].parent / "bad.md"
    bad.write_text("# Task\n{{ report_text }}\n", encoding="utf-8")
    with pytest.raises(UndefinedError):
        build_request(make_step(files, system=[bad]), {}, {"report_text": "x"}, {})


def test_cot_puts_reasoning_first_in_output_schema(files):
    req = build_request(make_step(files), {}, {"report_text": "x"}, {"cot": True})
    assert list(req.output_schema["properties"])[0] == "reasoning"
    plain = build_request(make_step(files), {}, {"report_text": "x"}, {})
    assert "reasoning" not in plain.output_schema["properties"]


def test_user_message_section_order_and_reminder_toggle(files):
    ctx = {
        "extract0": {"category": "cheat"},
        "lookup": {
            "calls": [],
            "facts": [
                {"tool": "get_match_record", "args": {"game_id": "M1"}, "result": {"found": True}}
            ],
        },
    }
    on = build_request(make_step(files), ctx, {"report_text": "IN"}, {"reminder": True})
    t = on.user_text
    assert (
        t.index("# 확정 상태") < t.index("# 조회 사실") < t.index("# Input") < t.index("# Reminder")
    )
    assert "get_match_record" in t and "REMIND-ME" in t
    off = build_request(make_step(files), ctx, {"report_text": "IN"}, {})
    assert "# Reminder" not in off.user_text


def test_selected_context_uses_selector_and_full_uses_everything(files):
    ctx = {"a": {"x": 1}, "b": {"y": 2}}

    def selector(ctx, run_vars):
        return {"confirmed": {"b": ctx["b"]}, "report_text": "SEL"}

    step = make_step(files, context_selector=selector)
    sel = build_request(step, ctx, {"report_text": "IN"}, {"context": "selected"})
    assert '"y": 2' in sel.user_text and '"x": 1' not in sel.user_text
    assert "SEL" in sel.user_text
    full = build_request(step, ctx, {"report_text": "IN"}, {"context": "full"})
    assert '"x": 1' in full.user_text and '"y": 2' in full.user_text and "IN" in full.user_text


def test_prompt_json_mode_has_no_output_format_and_adds_static_instruction(files):
    step = make_step(files)
    req = build_request(step, {}, {"report_text": "x"}, {"structured_mode": "prompt_json"})
    assert req.output_schema is None
    last = req.system_blocks[-1]
    assert "JSON" in last["text"] and last.get("cache_control") == {"type": "ephemeral"}


def test_run_returns_validated_output_and_trace(files):
    fake = FakeLLMClient([READY])
    out, trace = make_step(files).run(fake, {}, {"report_text": "x"}, {})
    assert out["category"] == "cheat"
    assert trace.schema_valid is True and trace.error is None
    assert trace.step == "extract" and trace.model == "haiku"
    assert len(trace.prompt_hash) == 12
    assert trace.rendered_input == fake.calls[0]["messages"][0]["content"]
    assert fake.calls[0]["output_format"]["type"] == "object"


def test_run_params_merge_step_max_tokens_and_effort(files):
    fake = FakeLLMClient([READY, READY])
    step = make_step(files, max_tokens=321)
    step.run(fake, {}, {"report_text": "x"}, {})
    step.run(fake, {}, {"report_text": "x"}, {}, params={"max_tokens": 99, "effort": "low"})
    assert fake.calls[0]["params"]["max_tokens"] == 321
    assert fake.calls[1]["params"] == {"max_tokens": 99, "effort": "low"}


def test_cot_reasoning_kept_in_trace_but_not_in_ctx_output(files):
    fake = FakeLLMClient([{**READY, "reasoning": "because"}])
    out, trace = make_step(files).run(fake, {}, {"report_text": "x"}, {"cot": True})
    assert "reasoning" not in out
    assert trace.parsed["reasoning"] == "because"


def test_validation_failure_retries_once_with_error_message(files):
    fake = FakeLLMClient(["not json", READY])
    out, trace = make_step(files).run(fake, {}, {"report_text": "x"}, {})
    assert out["category"] == "cheat"
    assert trace.schema_valid is True and trace.validation_retries == 1
    assert len(fake.calls) == 2
    retry_messages = fake.calls[1]["messages"]
    assert retry_messages[-1]["role"] == "user" and "invalid" in retry_messages[-1]["content"]
    assert retry_messages[-2]["role"] == "assistant"


def test_validation_failure_twice_marks_step_failed(files):
    fake = FakeLLMClient(["not json", {"answer_status": "maybe"}])
    out, trace = make_step(files).run(fake, {}, {"report_text": "x"}, {})
    assert out is None
    assert trace.schema_valid is False and trace.error


def test_prompt_json_mode_parses_fenced_json(files):
    fenced = "```json\n" + '{"answer_status":"ready","category":"x"}' + "\n```"
    fake = FakeLLMClient([fenced])
    out, trace = make_step(files).run(
        fake, {}, {"report_text": "x"}, {"structured_mode": "prompt_json"}
    )
    assert out["category"] == "x" and trace.schema_valid is True
    assert fake.calls[0]["output_format"] is None


def test_trace_sums_usage_and_cost_over_retry(files):
    from triage_core.llm.client import LLMResult
    from triage_core.usage import TokenUsage

    bad = LLMResult(text="nope", usage=TokenUsage(input_tokens=10, output_tokens=1), cost_usd=0.5)
    good = LLMResult(
        text="{}",
        parsed_json=READY,
        usage=TokenUsage(input_tokens=20, output_tokens=2),
        cost_usd=0.25,
    )
    _, trace = make_step(files).run(FakeLLMClient([bad, good]), {}, {"report_text": "x"}, {})
    assert trace.usage.input_tokens == 30 and trace.usage.output_tokens == 3
    assert trace.cost_usd == pytest.approx(0.75)
