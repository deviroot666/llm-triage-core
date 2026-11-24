from toy_domain.chain import build_chain
from toy_domain.tools import registry

from triage_core.llm.client import FakeLLMClient
from triage_core.prompts import PromptTemplate, lint_prompt

RUN_VARS = {"fewshot": 3, "cot": False, "rubric": "v1", "context": "full", "reminder": False}
INPUTS = {"report_text": "Player Zedd used an aimbot in match M2001.", "reporter_id": "U100"}
EXTRACT_OK = {
    "answer_status": "ready",
    "missing_fields": [],
    "follow_up_questions": [],
    "category": "cheat",
    "game_id": "M2001",
}
EXTRACT_NEED = {
    **EXTRACT_OK,
    "answer_status": "need_info",
    "game_id": None,
    "missing_fields": ["game_id"],
    "follow_up_questions": ["Which match did this happen in?"],
}
SCORE_OK = {
    "answer_status": "ready",
    "missing_fields": [],
    "follow_up_questions": [],
    "priority": "P1",
    "evidence_score": 2,
}


def happy_script(tool_use, final_text):
    return [
        EXTRACT_OK,
        tool_use("get_match_record", {"game_id": "M2001"}, "tu_1"),
        tool_use("get_report_history", {"reporter_id": "U100"}, "tu_2"),
        final_text("lookups done"),
        SCORE_OK,
    ]


def run(fake, run_vars=None, **kwargs):
    chain = build_chain(run_vars or RUN_VARS)
    return chain.run(fake, INPUTS, run_vars or RUN_VARS, **kwargs)


def test_full_chain_runs_with_two_tool_round_trips_and_raw_facts(tool_use, final_text):
    fake = FakeLLMClient(happy_script(tool_use, final_text))
    result = run(fake)
    assert result.status == "ok"
    facts = result.ctx["lookup"]["facts"]
    assert facts[0]["result"] == registry.execute("get_match_record", {"game_id": "M2001"}).result
    assert [f["tool"] for f in facts] == ["get_match_record", "get_report_history"]
    assert "lookups done" not in str(facts)
    assert result.ctx["score"]["priority"] == "P1"


def test_block_order_cache_control_and_no_dynamic_text_in_system(tool_use, final_text):
    fake = FakeLLMClient(happy_script(tool_use, final_text))
    run(fake)
    extract_call, lookup_call = fake.calls[0], fake.calls[1]
    blocks = extract_call["system_blocks"]
    assert [
        ("Task" in b["text"], "Rubric" in b["text"], "Examples" in b["text"]) for b in blocks
    ] == [
        (True, False, False),
        (False, True, False),
        (False, False, True),
    ]
    assert [b.get("cache_control") for b in blocks] == [None, None, {"type": "ephemeral"}]
    assert extract_call["tools"] is None
    assert [t["name"] for t in lookup_call["tools"]] == ["get_match_record", "get_report_history"]
    assert lookup_call["system_blocks"][-1]["cache_control"] == {"type": "ephemeral"}
    for call in fake.calls:
        assert "Zedd" not in "".join(b["text"] for b in call["system_blocks"])
    assert "Zedd" in extract_call["messages"][0]["content"]


def test_need_info_stops_before_lookup(tool_use, final_text):
    fake = FakeLLMClient([EXTRACT_NEED])
    result = run(fake)
    assert result.status == "need_info" and len(fake.calls) == 1
    assert result.ctx["extract"]["follow_up_questions"]


def test_validation_failure_in_chain_is_retried(tool_use, final_text):
    fake = FakeLLMClient(["garbage"] + happy_script(tool_use, final_text))
    result = run(fake)
    assert result.status == "ok" and result.traces[0].validation_retries == 1


def test_variants_cot_fewshot_zero_and_reminder(tool_use, final_text):
    run_vars = {**RUN_VARS, "cot": True, "fewshot": 0, "reminder": True}
    script = happy_script(tool_use, final_text)
    script[0] = {**EXTRACT_OK, "reasoning": "match id is explicit"}
    script[-1] = {**SCORE_OK, "reasoning": "cheat with evidence"}
    fake = FakeLLMClient(script)
    result = run(fake, run_vars)
    first = fake.calls[0]
    assert list(first["output_format"]["properties"])[0] == "reasoning"
    assert not any("Examples" in b["text"] for b in first["system_blocks"])
    assert first["messages"][0]["content"].rstrip().splitlines()[-2] == "# Reminder"
    assert result.traces[0].parsed["reasoning"] == "match id is explicit"
    assert "reasoning" not in result.ctx["extract"]


def test_model_overrides_change_only_the_named_step(tool_use, final_text):
    fake = FakeLLMClient(happy_script(tool_use, final_text))
    chain = build_chain(RUN_VARS, {"extract": "sonnet"})
    chain.run(fake, INPUTS, RUN_VARS)
    assert [c["model"] for c in fake.calls] == ["sonnet", "haiku", "haiku", "haiku", "sonnet"]


def test_toy_prompts_have_all_standard_sections():
    chain = build_chain(RUN_VARS)
    for step in chain.steps:
        texts = [PromptTemplate.from_file(p).render() for p in step.system]
        texts.append(step.user_template.read_text(encoding="utf-8"))
        assert lint_prompt(texts) == [], step.name


def test_measured_prefixes_feed_cache_warning(tool_use, final_text):
    fake = FakeLLMClient(happy_script(tool_use, final_text))
    chain = build_chain(RUN_VARS)
    measured = chain.measure_prefixes(fake, RUN_VARS)
    assert set(measured) == {"extract", "lookup", "score"}
    chain.cache_min_tokens = {"haiku": 1}  # force "should be cached"
    result = chain.run(fake, INPUTS, RUN_VARS, warm=True)
    assert result.traces[0].cache_warning  # Fake reports no cache reads
