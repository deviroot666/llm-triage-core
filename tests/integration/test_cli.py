import shutil
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from toy_responder import ToyResponder
from triage_core import cli
from triage_core.api import create_project_app
from triage_core.project import ProjectError, load_project

TOY = Path(__file__).parents[2] / "examples" / "toy_domain"


@pytest.fixture
def project_dir(tmp_path, monkeypatch):
    """A copy of the toy project as the current directory, in fake mode."""
    root = tmp_path / "toy_project"

    def ignore(directory, names):
        skipped = {"__pycache__", "prompts"}
        if Path(directory) == TOY:  # generated outputs only at the top level (not configs/runs)
            skipped |= {"runs", "reports"}
        return [n for n in names if n in skipped]

    shutil.copytree(TOY, root, ignore=ignore)
    monkeypatch.chdir(root)
    monkeypatch.setenv("TRIAGE_FAKE_LLM", "1")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    yield root
    sys.path[:] = [p for p in sys.path if p != str(root.resolve())]


def test_load_project_resolves_paths_and_imports_the_chain(project_dir):
    project = load_project()
    assert (
        project.name == "toy-domain"
        and project.dataset == project_dir.resolve() / "data" / "cases.jsonl"
    )
    assert callable(project.chain_factory) and project.custom_metrics is None
    assert project.default_run_vars["fewshot"] == 3


def test_load_project_errors(tmp_path):
    with pytest.raises(ProjectError, match="no triage.yaml"):
        load_project(tmp_path)
    (tmp_path / "triage.yaml").write_text("name: x\n", encoding="utf-8")
    with pytest.raises(ProjectError, match="chain_factory"):
        load_project(tmp_path)
    (tmp_path / "triage.yaml").write_text(
        "name: x\nchain_factory: nope.mod:f\neval_spec: e.yaml\ndataset: d.jsonl\n",
        encoding="utf-8",
    )
    with pytest.raises(ProjectError, match="cannot import"):
        load_project(tmp_path)


def test_eval_run_report_end_to_end_in_fake_mode(project_dir, capsys):
    assert cli.eval_main(["run", "configs/runs/Run-01.yaml"]) == 0
    out = capsys.readouterr().out
    assert "Run Run-01: 10 cases x 2 repeat(s)" in out and "classification.category.accuracy" in out
    assert cli.eval_main(["run", "configs/runs/Run-02.yaml"]) == 0
    assert cli.eval_main(["report"]) == 0
    assert (project_dir / "runs" / "Run-02" / "summary.json").is_file()
    assert (project_dir / "reports" / "history.csv").is_file()
    assert load_workbook(project_dir / "reports" / "eval_results.xlsx").sheetnames[:2] == [
        "History",
        "ModelCompare",
    ]
    assert cli.eval_main(["report", "--runs", "Run-01"]) == 0


def test_limit_and_error_exit_codes(project_dir, capsys):
    assert cli.eval_main(["run", "configs/runs/Run-01.yaml", "--limit", "2"]) == 0
    assert "debug run" in capsys.readouterr().out
    assert cli.eval_main(["run", "configs/runs/Run-01.yaml"]) == 2  # run id already has results
    assert "already has results" in capsys.readouterr().err
    assert cli.eval_main(["run", "configs/runs/Run-03.yaml"]) == 2  # parent Run-02 never ran
    assert "no run record" in capsys.readouterr().err


def test_two_changed_variables_need_allow_multi(project_dir, capsys):
    assert cli.eval_main(["run", "configs/runs/Run-01.yaml"]) == 0
    cfg = project_dir / "configs" / "runs" / "Run-02.yaml"
    cfg.write_text(
        cfg.read_text(encoding="utf-8").replace("score: haiku", "score: sonnet"), encoding="utf-8"
    )
    capsys.readouterr()
    assert cli.eval_main(["run", "configs/runs/Run-02.yaml"]) == 2
    assert "2 variable groups" in capsys.readouterr().err
    assert cli.eval_main(["run", "configs/runs/Run-02.yaml", "--allow-multi"]) == 0
    assert "warning: multiple variable groups" in capsys.readouterr().out


def test_missing_api_key_is_a_clean_error_for_the_api_backend(project_dir, monkeypatch, capsys):
    monkeypatch.delenv("TRIAGE_FAKE_LLM")
    monkeypatch.setenv("TRIAGE_LLM_BACKEND", "api")
    assert cli.eval_main(["run", "configs/runs/Run-01.yaml"]) == 2
    assert "ANTHROPIC_API_KEY" in capsys.readouterr().err


def test_project_app_runs_the_flow_and_keeps_state_under_the_project(project_dir):
    client = TestClient(create_project_app(load_project(), client=ToyResponder()))
    first = client.post(
        "/analyze",
        json={"input": {"report_text": "Zedd used an aimbot in M2001.", "reporter_id": "U1"}},
    ).json()
    assert first["status"] == "ok" and first["result"]["ctx"]["score"]["priority"] == "P1"
    assert (project_dir / "state.db").is_file()
    assert (project_dir / "logs" / "requests.jsonl").is_file()
    assert client.get(f"/requests/{first['request_id']}").json()["status"] == "ok"


def test_serve_binds_loopback_only(project_dir, monkeypatch):
    import uvicorn

    seen = {}
    monkeypatch.setattr(uvicorn, "run", lambda app, host, port: seen.update(host=host, port=port))
    assert cli.serve_main(["--port", "8123"]) == 0
    assert seen == {"host": "127.0.0.1", "port": 8123}
