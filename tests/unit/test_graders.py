import pytest

from triage_core.eval import graders as g


def test_exact_and_exact_nullable_hallucination():
    assert g.exact("cheat", "cheat") == {"correct": True}
    assert g.exact("cheat", None) == {"correct": False}
    ok = g.exact_nullable(None, None)
    assert ok["correct"] and not ok["hallucination"] and ok["expected_null"]
    halluc = g.exact_nullable(None, "M2001")
    assert not halluc["correct"] and halluc["hallucination"]
    miss = g.exact_nullable("M2001", None)
    assert not miss["correct"] and not miss["hallucination"] and not miss["expected_null"]
    agg = g.aggregate("exact_nullable", [ok, halluc, miss])
    assert agg["accuracy"] == pytest.approx(1 / 3)
    assert agg["hallucination_rate"] == pytest.approx(1 / 2)  # over expected-null cases only


def test_exact_nullable_rate_undefined_without_null_cases():
    agg = g.aggregate("exact_nullable", [g.exact_nullable("a", "a")])
    assert agg["hallucination_rate"] is None


def test_set_grader_and_micro_f1():
    r1 = g.set_grader(["cheat", "griefing"], ["cheat"])
    assert (r1["tp"], r1["fp"], r1["fn"], r1["exact"]) == (1, 0, 1, False)
    r2 = g.set_grader(["cheat"], ["cheat", "other"])
    assert (r2["tp"], r2["fp"], r2["fn"]) == (1, 1, 0)
    r3 = g.set_grader([], None)
    assert r3["exact"] and r3["tp"] == 0
    agg = g.aggregate("set", [r1, r2])
    assert agg["precision"] == pytest.approx(2 / 3)
    assert agg["recall"] == pytest.approx(2 / 3)
    assert agg["f1"] == pytest.approx(2 / 3)
    assert agg["exact_rate"] == 0
    assert g.aggregate("set", [r3])["f1"] is None


def test_keywords_ratio_case_insensitive_and_empty():
    r = g.keywords(["aimbot", "M2001"], "He used an AimBot.")
    assert r == {"hit": 1, "total": 2, "score": 0.5}
    assert g.keywords([], "x")["score"] == 1.0
    assert g.keywords(["a"], None)["score"] == 0.0
    assert g.aggregate("keywords", [r, g.keywords([], "x")]) == {"mean_score": 0.75}
    assert g.aggregate("keywords", []) == {"mean_score": None}


ORDER = ["P4", "P3", "P2", "P1"]


def test_ordinal_exact_within_and_mae():
    same = g.ordinal("P1", "P1", ORDER, 1)
    near = g.ordinal("P1", "P2", ORDER, 1)
    far = g.ordinal("P1", "P4", ORDER, 1)
    bad = g.ordinal("P1", "P9", ORDER, 1)
    none = g.ordinal("P1", None, ORDER, 1)
    assert (same["exact"], same["within"], same["abs_error"]) == (True, True, 0)
    assert (near["exact"], near["within"], near["abs_error"]) == (False, True, 1)
    assert (far["within"], far["abs_error"]) == (False, 3)
    assert bad["abs_error"] is None and none["within"] is False
    agg = g.aggregate("ordinal", [same, near, far, bad])
    assert agg["exact_rate"] == 0.25
    assert agg["within_1"] == 0.5
    assert agg["mae"] == pytest.approx((0 + 1 + 3) / 3)


def test_ordinal_tolerance_zero_names_metric_within_0():
    agg = g.aggregate("ordinal", [g.ordinal(2, 1, [0, 1, 2], 0)])
    assert agg["within_0"] == 0.0 and agg["exact_rate"] == 0.0


def test_ordinal_rejects_unknown_expected():
    with pytest.raises(ValueError):
        g.ordinal("P9", "P1", ORDER)


def test_answer_status_prf_and_confusion():
    rows = [
        g.answer_status("need_info", "need_info"),  # tp
        g.answer_status("unsupported", "ok"),  # fn
        g.answer_status("ok", "need_info"),  # fp
        g.answer_status("ok", "ok"),  # tn
        g.answer_status("need_info", "unsupported"),  # tp (positive either way)
        g.answer_status("ok", "error"),  # tn (error is not a refusal)
    ]
    agg = g.aggregate("answer_status", rows)
    assert agg["precision"] == pytest.approx(2 / 3)
    assert agg["recall"] == pytest.approx(2 / 3)
    assert agg["f1"] == pytest.approx(2 / 3)
    assert agg["confusion"]["need_info"]["unsupported"] == 1
    assert agg["confusion"]["ok"]["error"] == 1
    assert agg["confusion"]["unsupported"]["ok"] == 1


def test_answer_status_f1_undefined_without_positives():
    assert g.aggregate("answer_status", [g.answer_status("ok", "ok")])["f1"] is None


def test_tool_calls_sets_and_aggregate():
    calls = [{"tool": "get_match_record"}, {"tool": "get_match_record"}, {"tool": "extra"}]
    r = g.tool_calls(["get_match_record", "get_report_history"], calls)
    assert (r["tp"], r["fp"], r["fn"], r["exact"], r["n_calls"]) == (1, 1, 1, False, 3)
    assert r["missing"] == ["get_report_history"] and r["extra"] == ["extra"]
    perfect = g.tool_calls(["a"], [{"tool": "a"}])
    assert perfect["exact"]
    agg = g.aggregate("tool_calls", [r, perfect])
    assert agg["recall"] == pytest.approx(2 / 3)
    assert agg["precision"] == pytest.approx(2 / 3)
    assert agg["exact_match_rate"] == 0.5
    assert agg["avg_tool_calls"] == 2.0
    assert g.tool_calls([], None)["exact"]


def test_unknown_grader_in_aggregate():
    with pytest.raises(ValueError):
        g.aggregate("nope", [])


SPEC = {
    "tasks": {
        "classification": {"fields": {"category": {"grader": "exact", "path": "extract.category"}}},
        "extraction": {
            "fields": {"game_id": {"grader": "exact_nullable", "path": "extract.game_id"}}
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


def test_grade_case_ok_case_grades_every_task():
    predicted = {
        "status": "ok",
        "ctx": {
            "extract": {"category": "cheat", "game_id": "M2001"},
            "lookup": {"calls": [{"tool": "get_match_record"}], "facts": []},
            "score": {"priority": "P2"},
        },
    }
    expected = {
        "status": "ok",
        "extract.category": "cheat",
        "extract.game_id": "M2001",
        "lookup.tools": ["get_match_record"],
        "score.priority": "P1",
    }
    grades = g.grade_case(SPEC, expected, predicted)
    assert grades["classification"]["category"]["correct"]
    assert grades["extraction"]["game_id"]["correct"]
    assert grades["tool_use"]["tools"]["exact"]
    assert grades["scoring"]["priority"]["within"] and not grades["scoring"]["priority"]["exact"]
    assert grades["answerability"]["refusal"]["tn"] == 1


def test_grade_case_non_ok_expected_grades_status_only():
    grades = g.grade_case(
        SPEC, {"status": "need_info"}, {"status": "need_info", "ctx": {"extract": {}}}
    )
    assert list(grades) == ["answerability"] and grades["answerability"]["refusal"]["tp"] == 1


def test_grade_case_skips_fields_missing_from_expected_and_scores_absent_prediction_wrong():
    grades = g.grade_case(
        SPEC, {"status": "ok", "extract.category": "cheat"}, {"status": "need_info", "ctx": {}}
    )
    assert grades["classification"]["category"]["correct"] is False
    assert "extraction" not in grades and "tool_use" not in grades and "scoring" not in grades


def test_load_eval_spec_validates(tmp_path):
    good = tmp_path / "ok.yaml"
    good.write_text(
        "tasks:\n  t:\n    fields:\n      a: {grader: exact, path: x.y}\n"
        "      b: {grader: tool_calls, step: lookup}\n",
        encoding="utf-8",
    )
    assert "t" in g.load_eval_spec(good)["tasks"]
    for body, msg in [
        ("tasks:\n  t:\n    fields:\n      a: {grader: nope, path: x}\n", "unknown grader"),
        ("tasks:\n  t:\n    fields:\n      a: {grader: ordinal, path: x}\n", "order"),
        ("tasks:\n  t:\n    fields:\n      a: {grader: tool_calls}\n", "step"),
        ("tasks:\n  t:\n    fields:\n      a: {grader: exact}\n", "path"),
        ("other: 1\n", "tasks"),
    ]:
        bad = tmp_path / "bad.yaml"
        bad.write_text(body, encoding="utf-8")
        with pytest.raises(ValueError, match=msg):
            g.load_eval_spec(bad)


def test_resolve_dotted_path():
    ctx = {"extract": {"a": {"b": 1}, "n": None}}
    assert g.resolve(ctx, "extract.a.b") == 1
    assert g.resolve(ctx, "extract.n") is None
    assert g.resolve(ctx, "score.x") is None
