import csv
from pathlib import Path

import pytest
from openpyxl import load_workbook
from toy_domain.chain import build_chain

from toy_responder import ToyResponder
from triage_core.eval.dataset import dataset_hash, load_cases
from triage_core.eval.graders import load_eval_spec
from triage_core.eval.report import build_report
from triage_core.eval.runlog import RunConfigError, load_run_config
from triage_core.eval.runner import run_eval

TOY = Path(__file__).parents[2] / "examples" / "toy_domain"
FEWSHOTS = [TOY / "prompts" / "extract" / "fewshot.md", TOY / "prompts" / "score" / "fewshot.md"]
RUN_IDS = ["Run-01", "Run-02", "Run-03"]


def run_all(runs_dir, only=None, custom_metrics=None):
    spec = load_eval_spec(TOY / "eval_spec.yaml")
    data = TOY / "data" / "cases.jsonl"
    cases = load_cases(data, "test", fewshot_paths=FEWSHOTS)
    client = ToyResponder(cost_by_model={"haiku": 0.001, "sonnet": 0.003})
    summaries = {}
    for run_id in only or RUN_IDS:
        config = load_run_config(TOY / "configs" / "runs" / f"{run_id}.yaml")
        summaries[run_id] = run_eval(
            config,
            cases,
            build_chain,
            client,
            spec,
            runs_dir=runs_dir,
            dataset_hash=dataset_hash(data),
            custom_metrics=custom_metrics,
        )
    return cases, summaries


@pytest.fixture(scope="module")
def toy(tmp_path_factory):
    base = tmp_path_factory.mktemp("toy")
    cases, summaries = run_all(base / "runs")
    paths = build_report(base / "runs", base / "reports")
    return base, cases, summaries, paths


def test_toy_dataset_has_ten_reviewed_test_cases_and_no_fewshot_overlap():
    cases = load_cases(TOY / "data" / "cases.jsonl", "test", fewshot_paths=FEWSHOTS)
    assert len(cases) == 10 and all(c.label_status == "reviewed" for c in cases)


def test_runs_directory_and_history_csv_are_created(toy):
    base, _, _, paths = toy
    for run_id in RUN_IDS:
        files = sorted(p.name for p in (base / "runs" / run_id).iterdir())
        assert files == ["config.yaml", "results.jsonl", "summary.json"]
    with paths["history_csv"].open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.reader(f))
    assert rows[0][:4] == ["Run ID", "날짜", "모델", "Prompt 버전"]
    assert [r[0] for r in rows[1:]] == RUN_IDS


def test_xlsx_has_the_four_sheet_kinds(toy):
    _, _, _, paths = toy
    wb = load_workbook(paths["xlsx"])
    assert wb.sheetnames[:2] == ["History", "ModelCompare"]
    for kind in ("PerCase", "Failures"):
        assert [f"{kind}_{r}" for r in RUN_IDS] == [n for n in wb.sheetnames if n.startswith(kind)]


def test_history_sheet_columns_numbers_and_delta(toy):
    _, _, summaries, paths = toy
    ws = load_workbook(paths["xlsx"])["History"]
    header = [c.value for c in ws[1]]
    for name in ("Run ID", "날짜", "모델", "Prompt 버전", "평균 응답(s)", "총비용($)", "개선사항"):
        assert name in header
    assert ws.freeze_panes == "A2"
    col = {name: i for i, name in enumerate(header)}
    rows = {r[0].value: r for r in ws.iter_rows(min_row=2)}
    prio = rows["Run-01"][col["scoring.priority.within_1"]]
    assert isinstance(prio.value, float) and prio.number_format == "0.0%"
    assert prio.value == pytest.approx(summaries["Run-01"]["primary"]["scoring"]["mean"])
    assert rows["Run-01"][col["Δ scoring"]].value is None  # baseline has no parent
    delta = rows["Run-02"][col["Δ scoring"]]
    # openpyxl reads a stored 0.0 back as int 0, so only require a number here
    assert delta.value == 0 and not isinstance(delta.value, bool)
    assert delta.number_format == "0.0%"
    cost = rows["Run-03"][col["총비용($)"]]
    assert isinstance(cost.value, float) and cost.value > rows["Run-02"][col["총비용($)"]].value
    assert rows["Run-02"][col["개선사항"]].value == "few-shot 0 -> 3"
    assert "노이즈" in rows["Run-02"][col["노이즈 판정"]].value


def test_model_compare_lists_only_the_models_only_pair(toy):
    _, _, _, paths = toy
    ws = load_workbook(paths["xlsx"])["ModelCompare"]
    header = [c.value for c in ws[1]]
    rows = list(ws.iter_rows(min_row=2, values_only=True))
    assert len(rows) == 1
    row = dict(zip(header, rows[0], strict=True))
    assert row["Run"] == "Run-03" and row["Parent"] == "Run-02"
    assert "score=haiku" in row["모델(parent)"] and "score=sonnet" in row["모델(run)"]
    assert row["비용 배율"] > 1


def test_percase_and_failures_sheets_show_the_designed_failures(toy):
    _, _, summaries, paths = toy
    wb = load_workbook(paths["xlsx"])
    per_case = list(wb["PerCase_Run-01"].iter_rows(min_row=2, values_only=True))
    assert len(per_case) == 20  # 10 cases x 2 repeats
    failed = {r[0] for r in per_case if r[5] == "fail"}
    assert failed == {"T-009", "T-010"}
    ws = wb["Failures_Run-01"]
    header = [c.value for c in ws[1]]
    assert header[:5] == ["case_id", "repeat", "실패 유형", "상세", "reasoning"]
    rows = list(ws.iter_rows(min_row=2, values_only=True))
    detail_types = {r[2] for r in rows if r[0]}
    assert detail_types == {"wrong_label", "priority_off_by_n"}
    counts = {r[7]: r[8] for r in rows if r[7]}
    assert counts == {"wrong_label": 2, "priority_off_by_n": 2} == summaries["Run-01"]["failures"]


def test_one_variable_rule_holds_across_the_toy_configs(tmp_path):
    spec_runs = tmp_path / "runs"
    _, summaries = run_all(spec_runs)
    assert summaries["Run-02"]["changed_actual"] == ["prompt_variant.fewshot"]
    assert summaries["Run-03"]["changed_actual"] == ["models"]
    assert all(s["warnings"] == [] for s in summaries.values())
    with pytest.raises(RunConfigError):  # same run id twice
        run_all(spec_runs, only=["Run-01"])


def test_report_skips_unfinished_runs_and_rejects_empty(toy, tmp_path):
    base, _, _, _ = toy
    partial = tmp_path / "runs"
    (partial / "Run-09").mkdir(parents=True)
    (partial / "Run-09" / "config.yaml").write_text("run_id: Run-09\n", encoding="utf-8")
    with pytest.raises(ValueError, match="no finished runs"):
        build_report(partial, tmp_path / "reports")
    result = build_report(base / "runs", tmp_path / "r2", run_ids=["Run-01", "Run-09"])
    assert result["runs"] == ["Run-01"] and result["skipped"] == ["Run-09"]


def test_custom_metrics_become_history_columns(tmp_path):
    runs = tmp_path / "runs"
    run_all(runs, only=["Run-01"], custom_metrics=lambda records: {"score_consistency": 0.9})
    run_all(runs, only=["Run-02"])  # no custom metric: its cell stays empty
    paths = build_report(runs, tmp_path / "reports")
    ws = load_workbook(paths["xlsx"])["History"]
    header = [c.value for c in ws[1]]
    assert header.count("custom.score_consistency") == 1
    # custom columns sit between the task primaries and the latency/cost columns
    assert header.index("scoring.priority.within_1") < header.index("custom.score_consistency")
    assert header.index("custom.score_consistency") < header.index("평균 응답(s)")
    col = header.index("custom.score_consistency")
    cells = {r[0].value: r[col].value for r in ws.iter_rows(min_row=2)}
    assert cells == {"Run-01": 0.9, "Run-02": None}
    with paths["history_csv"].open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.reader(f))
    assert rows[0][col] == "custom.score_consistency" and rows[1][col] == "0.9"
    assert rows[2][col] == ""


def test_history_has_no_custom_columns_without_custom_metrics(tmp_path):
    run_all(tmp_path / "runs", only=["Run-01"])
    paths = build_report(tmp_path / "runs", tmp_path / "reports")
    header = [c.value for c in load_workbook(paths["xlsx"])["History"][1]]
    assert not [h for h in header if str(h).startswith("custom.")]
