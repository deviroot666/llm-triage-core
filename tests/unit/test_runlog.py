import pytest

from triage_core.eval.runlog import (
    RunConfigError,
    RunWriter,
    build_run_record,
    change_groups,
    check_comparable,
    check_one_variable,
    load_results,
    load_run_config,
)

PARENT = {
    "run_id": "Run-01",
    "parent": None,
    "changed": None,
    "description": "baseline",
    "prompt_version": "v1",
    "models": {"extract": "haiku", "lookup": "haiku", "score": "haiku"},
    "params": {"max_tokens": {"extract": 512, "score": 1024}, "effort": None},
    "prompt_variant": {"fewshot": 0, "cot": False, "rubric": "v1", "context": "full"},
    "dataset": {"split": "test"},
    "concurrency": 8,
    "repeats": 2,
}


def child(**changes):
    cfg = {**PARENT, "run_id": "Run-02", "parent": "Run-01", **changes}
    return cfg


def test_three_models_changed_is_one_group():
    cfg = child(models={"extract": "sonnet", "lookup": "sonnet", "score": "sonnet"})
    assert change_groups(PARENT, cfg) == ["models"]


def test_prompt_variant_keys_are_separate_groups():
    cfg = child(prompt_variant={**PARENT["prompt_variant"], "fewshot": 3, "cot": True})
    assert change_groups(PARENT, cfg) == ["prompt_variant.cot", "prompt_variant.fewshot"]


def test_params_leaves_group_and_excluded_keys_ignored():
    cfg = child(
        params={"max_tokens": {"extract": 256, "score": 512}, "effort": None},
        description="other text",
        concurrency=2,
        repeats=5,
        changed="params.max_tokens",
    )
    assert change_groups(PARENT, cfg) == ["params.max_tokens"]


def test_identical_config_has_no_groups():
    assert change_groups(PARENT, child()) == []


def test_two_groups_rejected_unless_allow_multi():
    cfg = child(prompt_version="v2", prompt_variant={**PARENT["prompt_variant"], "fewshot": 3})
    with pytest.raises(RunConfigError, match="2 variable groups"):
        check_one_variable(PARENT, cfg)
    actual, warnings = check_one_variable(PARENT, cfg, allow_multi=True)
    assert actual == ["prompt_variant.fewshot", "prompt_version"]
    assert any("multiple" in w for w in warnings)


def test_declared_changed_matches_group_or_warns():
    cfg = child(prompt_variant={**PARENT["prompt_variant"], "fewshot": 3}, changed="fewshot")
    assert check_one_variable(PARENT, cfg) == (["prompt_variant.fewshot"], [])
    models = child(models={**PARENT["models"], "score": "sonnet"}, changed="models.score")
    assert check_one_variable(PARENT, models)[1] == []
    wrong = child(prompt_variant={**PARENT["prompt_variant"], "cot": True}, changed="fewshot")
    assert any("declared changed" in w for w in check_one_variable(PARENT, wrong)[1])


def test_baseline_without_parent_has_no_checks():
    assert check_one_variable(None, PARENT) == ([], [])


def test_stored_record_can_be_diffed_as_a_parent_config():
    record = build_run_record(
        PARENT,
        changed_actual=[],
        warnings=[],
        prompt_hashes={"extract": "abc"},
        dataset_hash="h" * 64,
    )
    assert record["dataset_hash"] == "h" * 64 and "git_commit" in record and "date" in record
    assert change_groups(record, child()) == []


def test_check_comparable_rejects_other_dataset():
    check_comparable({"run_id": "Run-01", "dataset_hash": "a" * 64}, "a" * 64)
    with pytest.raises(RunConfigError, match="dataset hash"):
        check_comparable({"run_id": "Run-01", "dataset_hash": "a" * 64}, "b" * 64)


def test_run_writer_layout_and_no_overwrite(tmp_path):
    writer = RunWriter(tmp_path, "Run-01")
    writer.start({"run_id": "Run-01"})
    writer.append({"case_id": "A", "text": "한글"})
    writer.append({"case_id": "B"})
    writer.finish({"n": 2})
    assert sorted(p.name for p in (tmp_path / "Run-01").iterdir()) == [
        "config.yaml",
        "results.jsonl",
        "summary.json",
    ]
    assert [r["case_id"] for r in load_results(tmp_path, "Run-01")] == ["A", "B"]
    with pytest.raises(RunConfigError, match="already has results"):
        RunWriter(tmp_path, "Run-01").start({"run_id": "Run-01"})


def test_load_run_config_requires_run_id(tmp_path):
    path = tmp_path / "r.yaml"
    path.write_text("repeats: 1\n", encoding="utf-8")
    with pytest.raises(RunConfigError):
        load_run_config(path)
