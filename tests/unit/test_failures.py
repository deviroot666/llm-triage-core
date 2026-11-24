from test_graders import ORDER

from triage_core.eval.failures import classify_failures, summarize_failures
from triage_core.eval.graders import grade_case

SPEC = {
    "tasks": {
        "classification": {"fields": {"category": {"grader": "exact", "path": "extract.category"}}},
        "extraction": {
            "fields": {
                "game_id": {"grader": "exact_nullable", "path": "extract.game_id"},
                "content": {"grader": "keywords", "path": "extract.content"},
            }
        },
        "answerability": {"fields": {"refusal": {"grader": "answer_status"}}},
        "tool_use": {"fields": {"tools": {"grader": "tool_calls", "step": "lookup"}}},
        "scoring": {
            "fields": {
                "priority": {
                    "grader": "ordinal",
                    "path": "score.priority",
                    "order": ORDER,
                    "tolerance": 1,
                }
            }
        },
    }
}
EXPECTED = {
    "status": "ok",
    "extract.category": "cheat",
    "extract.game_id": "M2001",
    "extract.content": ["aimbot"],
    "lookup.tools": ["get_match_record", "get_report_history"],
    "score.priority": "P1",
}


def ok_predicted(**overrides):
    ctx = {
        "extract": {"category": "cheat", "game_id": "M2001", "content": "aimbot"},
        "lookup": {
            "calls": [{"tool": "get_match_record"}, {"tool": "get_report_history"}],
            "facts": [],
        },
        "score": {"priority": "P1"},
    }
    ctx.update(overrides)
    return {"status": "ok", "stop_reason": None, "ctx": ctx}


def failures(expected, predicted):
    grades = grade_case(SPEC, expected, predicted)
    return classify_failures(SPEC, expected, predicted, grades)


def types(found):
    return [f["type"] for f in found]


def test_perfect_case_has_no_failures():
    assert failures(EXPECTED, ok_predicted()) == []


def test_wrong_label_records_expected_to_predicted():
    found = failures(EXPECTED, ok_predicted(extract={"category": "bug", "game_id": "M2001"}))
    assert types(found) == ["wrong_label"]
    assert "cheat" in found[0]["detail"] and "bug" in found[0]["detail"]


def test_hallucinated_field_when_null_expected():
    expected = {**EXPECTED, "extract.game_id": None}
    found = failures(expected, ok_predicted())
    assert types(found) == ["hallucinated_field"]


def test_missing_and_extra_tool():
    lookup = {"calls": [{"tool": "get_match_record"}, {"tool": "other"}], "facts": []}
    found = failures(EXPECTED, ok_predicted(lookup=lookup))
    assert types(found) == ["missing_tool", "extra_tool"]
    assert found[0]["detail"] == "get_report_history" and found[1]["detail"] == "other"


def test_priority_off_by_n_only_when_not_exact():
    found = failures(EXPECTED, ok_predicted(score={"priority": "P3"}))
    assert found == [{"type": "priority_off_by_n", "detail": "2"}]
    assert failures(EXPECTED, ok_predicted(score={"priority": "P9"}))[0]["type"] == "wrong_label"


def test_status_mismatches():
    ok_exp, need_exp = EXPECTED, {"status": "need_info"}
    assert types(failures(ok_exp, {"status": "need_info", "ctx": {}})) == ["false_need_info"]
    assert types(failures(need_exp, ok_predicted())) == ["missed_need_info"]
    found = failures(need_exp, {"status": "unsupported", "ctx": {}})
    assert types(found) == ["wrong_label"] and "need_info→unsupported" in found[0]["detail"]
    assert failures(need_exp, {"status": "need_info", "ctx": {}}) == []


def test_error_statuses_map_to_stop_reason():
    for reason, expected_type in [
        ("api_error", "api_error"),
        ("schema_error", "schema_error"),
        ("step_error", "step_error"),
        ("some_stop_if_reason", "step_error"),
    ]:
        predicted = {"status": "error", "stop_reason": reason, "ctx": {}}
        assert types(failures(EXPECTED, predicted)) == [expected_type]


def test_summarize_counts_by_type_most_frequent_first():
    summary = summarize_failures(
        [
            [{"type": "wrong_label", "detail": "a"}],
            [{"type": "wrong_label", "detail": "b"}, {"type": "extra_tool", "detail": "x"}],
            [],
        ]
    )
    assert summary == {"wrong_label": 2, "extra_tool": 1}
    assert list(summary) == ["wrong_label", "extra_tool"]
