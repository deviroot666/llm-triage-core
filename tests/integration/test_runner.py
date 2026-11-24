import copy

import pytest
from test_toy_chain import RUN_VARS
from toy_domain.chain import build_chain

from toy_responder import ToyResponder
from triage_core.eval.dataset import Case
from triage_core.eval.runlog import RunConfigError, load_results, load_run_record
from triage_core.eval.runner import run_eval

SPEC = {
    "tasks": {
        "classification": {
            "primary": "category.accuracy",
            "fields": {"category": {"grader": "exact", "path": "extract.category"}},
        },
        "extraction": {
            "primary": "fields.accuracy",
            "fields": {"game_id": {"grader": "exact_nullable", "path": "extract.game_id"}},
        },
        "answerability": {
            "primary": "refusal.f1",
            "fields": {"refusal": {"grader": "answer_status"}},
        },
        "tool_use": {
            "primary": "tools.recall",
            "fields": {"tools": {"grader": "tool_calls", "step": "lookup"}},
        },
        "scoring": {
            "primary": "priority.within_1",
            "fields": {
                "priority": {
                    "grader": "ordinal",
                    "path": "score.priority",
                    "order": ["P4", "P3", "P2", "P1"],
                    "tolerance": 1,
                }
            },
        },
    }
}


def ok_case(cid, text, category, game_id, priority):
    return Case(
        id=cid,
        split="test",
        input={"report_text": f"[{cid}] {text}", "reporter_id": "U1"},
        expected={
            "status": "ok",
            "extract.category": category,
            "extract.game_id": game_id,
            "lookup.tools": ["get_match_record"],
            "score.priority": priority,
        },
    )


CASES = [
    ok_case("c1", "Zedd used an aimbot in match M2001.", "cheat", "M2001", "P1"),
    ok_case("c2", "He keeps insulting everyone in M2001.", "abuse", "M2001", "P3"),
    Case(
        id="c3",
        split="test",
        input={"report_text": "[c3] Someone cheated but I forgot the match.", "reporter_id": "U1"},
        expected={"status": "need_info"},
    ),
    ok_case("c4", "Strange bug on the map in M2002.", "bug", "M2002", "P3"),
    ok_case("c5", "A teammate went AFK in M2001.", "other", "M2001", "P3"),
]
CONFIG = {
    "run_id": "Run-01",
    "parent": None,
    "changed": None,
    "description": "baseline",
    "prompt_version": "v1",
    "models": {"extract": "haiku", "lookup": "haiku", "score": "haiku"},
    "params": {"max_tokens": {"extract": 512, "lookup": 512, "score": 512}, "effort": None},
    "prompt_variant": RUN_VARS,
    "dataset": {"split": "test"},
    "concurrency": 4,
    "repeats": 2,
}
DATA_HASH = "d" * 64


def run(tmp_path, config=None, cases=None, client=None, **kwargs):
    return run_eval(
        config or CONFIG,
        cases or CASES,
        build_chain,
        client or ToyResponder(),
        SPEC,
        runs_dir=tmp_path / "runs",
        dataset_hash=kwargs.pop("dataset_hash", DATA_HASH),
        **kwargs,
    )


def child(**changes):
    return {**copy.deepcopy(CONFIG), "run_id": "Run-02", "parent": "Run-01", **changes}


def test_full_run_writes_files_and_scores_the_toy_cases(tmp_path):
    summary = run(tmp_path)
    run_dir = tmp_path / "runs" / "Run-01"
    assert sorted(p.name for p in run_dir.iterdir()) == [
        "config.yaml",
        "results.jsonl",
        "summary.json",
    ]
    results = load_results(tmp_path / "runs", "Run-01")
    assert len(results) == 10 and {r["repeat"] for r in results} == {0, 1}
    assert summary["primary"]["classification"]["mean"] == 1.0
    assert summary["primary"]["scoring"]["mean"] == 1.0
    assert summary["primary"]["answerability"]["mean"] == 1.0  # c3 is the only refusal, caught
    assert summary["metrics"]["cost.total_usd"]["mean"] is not None
    assert summary["metrics"]["quality.error_rate"]["mean"] == 0.0
    record = load_run_record(tmp_path / "runs", "Run-01")
    assert record["dataset_hash"] == DATA_HASH
    assert set(record["prompt_hashes"]) == {"extract", "lookup", "score"}
    assert record["changed_actual"] == [] and "git_commit" in record and "core_version" in record


def test_warm_up_case_runs_alone_before_the_rest(tmp_path):
    client = ToyResponder(delay_s=0.01)
    run(tmp_path, client=client)
    first_chain_calls = client.calls[:4]  # extract, lookup x2, score
    assert all("[c1]" in c["messages"][0]["content"] for c in first_chain_calls)


def test_cases_run_in_parallel_after_warm_up(tmp_path):
    client = ToyResponder(delay_s=0.05)
    run(tmp_path, client=client)
    assert client.max_inflight > 1


def test_concurrency_one_is_sequential(tmp_path):
    client = ToyResponder(delay_s=0.005)
    run(tmp_path, config={**CONFIG, "concurrency": 1}, client=client)
    assert client.max_inflight == 1


def test_case_exception_is_recorded_and_run_continues(tmp_path):
    bad = ok_case("bad", "Zedd used an aimbot in M2001.", "cheat", "M2001", "P9")  # invalid label
    summary = run(tmp_path, cases=[CASES[0], bad, CASES[1]], config={**CONFIG, "repeats": 1})
    results = {r["case_id"]: r for r in load_results(tmp_path / "runs", "Run-01")}
    assert set(results) == {"c1", "bad", "c2"}
    assert results["bad"]["predicted"]["status"] == "error"
    assert results["bad"]["predicted"]["stop_reason"] == "runner_error"
    assert "P9" in results["bad"]["error"]
    assert results["c1"]["predicted"]["status"] == "ok"
    assert summary["metrics"]["quality.error_rate"]["mean"] == pytest.approx(1 / 3)


def test_limit_runs_first_cases_and_flags_the_record(tmp_path):
    summary = run(tmp_path, config={**CONFIG, "repeats": 1}, limit=2)
    assert summary["n_records"] == 2 and summary["limit"] == 2
    assert any("debug run" in w for w in summary["warnings"])
    assert load_run_record(tmp_path / "runs", "Run-01")["limit"] == 2


def test_two_variable_groups_are_refused_before_anything_runs(tmp_path):
    run(tmp_path)
    cfg = child(
        prompt_version="v2",
        prompt_variant={**RUN_VARS, "fewshot": 0},
        changed="fewshot",
    )
    with pytest.raises(RunConfigError, match="2 variable groups"):
        run(tmp_path, config=cfg)
    assert not (tmp_path / "runs" / "Run-02").exists()
    summary = run(tmp_path, config=cfg, allow_multi=True)
    assert any("multiple" in w for w in summary["warnings"])


def test_three_models_changed_together_is_allowed(tmp_path):
    run(tmp_path)
    cfg = child(
        models={"extract": "sonnet", "lookup": "sonnet", "score": "sonnet"}, changed="models"
    )
    summary = run(tmp_path, config=cfg)
    assert summary["changed_actual"] == ["models"] and summary["warnings"] == []


def test_dataset_hash_mismatch_with_parent_is_refused(tmp_path):
    run(tmp_path)
    cfg = child(prompt_variant={**RUN_VARS, "fewshot": 0}, changed="fewshot")
    with pytest.raises(RunConfigError, match="dataset hash"):
        run(tmp_path, config=cfg, dataset_hash="e" * 64)
    assert not (tmp_path / "runs" / "Run-02").exists()


def test_rerunning_an_existing_run_id_is_refused(tmp_path):
    run(tmp_path)
    with pytest.raises(RunConfigError, match="already has results"):
        run(tmp_path)


def test_unknown_parent_is_refused(tmp_path):
    with pytest.raises(RunConfigError, match="no run record"):
        run(tmp_path, config=child())


def test_static_prompt_hash_is_stable_and_follows_variants():
    from triage_core.pipeline import static_prompt_hash

    def hashes(run_vars):
        return {s.name: static_prompt_hash(s, run_vars) for s in build_chain(run_vars).steps}

    base = hashes(RUN_VARS)
    assert base == hashes(RUN_VARS)
    changed = hashes({**RUN_VARS, "fewshot": 0})
    assert changed["extract"] != base["extract"] and changed["lookup"] == base["lookup"]
