"""The toy chain and the eval runner on top of ClaudeCliClient, with a fake `claude` process."""

import json
import re
from pathlib import Path

import pytest
from openpyxl import load_workbook
from toy_domain.chain import build_chain
from toy_domain.tools import registry

from toy_responder import ToyResponder
from triage_core.eval.dataset import dataset_hash, load_cases
from triage_core.eval.graders import load_eval_spec
from triage_core.eval.report import build_report
from triage_core.eval.runlog import RunConfigError, load_run_config, load_run_record
from triage_core.eval.runner import run_eval
from triage_core.llm.cli_client import ClaudeCliClient

TOY = Path(__file__).parents[2] / "examples" / "toy_domain"
RUN_VARS = {"fewshot": 0, "cot": False, "rubric": "v1", "context": "full", "reminder": False}
MODELS = {"haiku": "claude-haiku-5-5", "sonnet": "claude-sonnet-5-5"}


class FakeClaude:
    """Answers like `claude -p --json-schema ...` for the toy domain, from the schema + prompt."""

    def __init__(self):
        self.calls = []

    def __call__(self, cmd, *, input, env, cwd, timeout):
        schema = json.loads(cmd[cmd.index("--json-schema") + 1])
        props = schema["properties"]
        self.calls.append({"props": sorted(props), "prompt": input})
        if "tool_calls" in props:  # emulated function calling
            if "(tool result:" in input:
                answer = {"tool_calls": [], "final_text": "lookups done"}
            else:
                game_id = re.search(r"M\d+", input.split("# Input")[-1])
                calls = (
                    [{"name": "get_match_record", "input": {"game_id": game_id.group()}}]
                    if game_id
                    else []
                )
                answer = {
                    "tool_calls": calls,
                    "final_text": None if calls else "nothing to look up",
                }
        elif "game_id" in props:
            text = input.split("# Input")[-1].lower()
            game_id = re.search(r"m\d+", text)
            answer = {
                "answer_status": "ready" if game_id else "need_info",
                "missing_fields": [] if game_id else ["game_id"],
                "follow_up_questions": [] if game_id else ["Which match?"],
                "category": "cheat" if "aimbot" in text else "other",
                "game_id": game_id.group().upper() if game_id else None,
            }
        else:
            cheat = '"category": "cheat"' in input
            answer = {
                "answer_status": "ready",
                "missing_fields": [],
                "follow_up_questions": [],
                "priority": "P1" if cheat else "P3",
                "evidence_score": 2 if cheat else 1,
            }
        usage = {
            "input_tokens": 3,
            "output_tokens": 40,
            "cache_creation_input_tokens": 900,
            "cache_read_input_tokens": 0,
        }
        out = {
            "is_error": False,
            "result": json.dumps(answer),
            "structured_output": answer,
            "usage": usage,
        }
        return 0, json.dumps(out), ""


def cli_client(tmp_path, runner=None):
    tier = {"max_prompt_tokens": None, "input": 0.1, "output": 0.5}
    tier |= {"cache_write": 0.125, "cache_read": 0.01}
    prices = {model: {"tiers": [tier]} for model in MODELS.values()}  # toy score uses sonnet
    return ClaudeCliClient(
        claude_path="claude",
        models=MODELS,
        pricing=prices,
        runner=runner or FakeClaude(),
        workdir=tmp_path / "work",
    )


def test_toy_chain_runs_through_the_cli_client_with_emulated_tool_calls(tmp_path):
    runner = FakeClaude()
    client = cli_client(tmp_path, runner)
    inputs = {"report_text": "Player Zedd used an aimbot in match M2001.", "reporter_id": "U100"}
    result = build_chain(RUN_VARS).run(client, inputs, RUN_VARS)
    assert result.status == "ok"
    facts = result.ctx["lookup"]["facts"]
    assert [f["tool"] for f in facts] == ["get_match_record"]
    # the app ran the tool: the fact is the real tool result, not model text
    assert facts[0]["result"] == registry.execute("get_match_record", {"game_id": "M2001"}).result
    assert result.ctx["score"]["priority"] == "P1"
    # one process per request: extract, lookup (ask for tools), lookup (after results), score
    steps = ["tool_calls" if "tool_calls" in c["props"] else c["props"][0] for c in runner.calls]
    assert steps == ["answer_status", "tool_calls", "tool_calls", "answer_status"]
    first = runner.calls[1]["prompt"]  # first lookup: the plain user message, not a transcript
    assert not first.startswith("Conversation so far:") and "# Input" in first
    assert runner.calls[2]["prompt"].startswith("Conversation so far:")  # tool results fed back
    assert "(tool result:" in runner.calls[2]["prompt"]
    assert result.total_cost_usd is not None and result.total_usage.cache_creation_input_tokens > 0


def test_need_info_still_stops_the_chain_on_the_cli_backend(tmp_path):
    client = cli_client(tmp_path)
    inputs = {"report_text": "Someone cheated but I forgot where.", "reporter_id": "U100"}
    result = build_chain(RUN_VARS).run(client, inputs, RUN_VARS)
    assert result.status == "need_info" and result.ctx["extract"]["follow_up_questions"]


def run(tmp_path, client, config_name, runs_dir):
    spec = load_eval_spec(TOY / "eval_spec.yaml")
    data = TOY / "data" / "cases.jsonl"
    cases = load_cases(data, "test")[:3]
    config = load_run_config(TOY / "configs" / "runs" / f"{config_name}.yaml")
    return run_eval(
        config,
        cases,
        build_chain,
        client,
        spec,
        runs_dir=runs_dir,
        dataset_hash=dataset_hash(data),
    )


def test_the_run_record_names_the_backend_and_the_history_shows_it(tmp_path):
    runs = tmp_path / "runs"
    run(tmp_path, cli_client(tmp_path), "Run-01", runs)
    assert load_run_record(runs, "Run-01")["llm_backend"] == "claude-cli"
    paths = build_report(runs, tmp_path / "reports")
    ws = load_workbook(paths["xlsx"])["History"]
    header = [c.value for c in ws[1]]
    assert header[:5] == ["Run ID", "날짜", "모델", "Prompt 버전", "백엔드"]
    assert [c.value for c in ws[2]][4] == "claude-cli"


def test_runs_from_different_backends_are_not_compared(tmp_path):
    runs = tmp_path / "runs"
    run(tmp_path, ToyResponder(), "Run-01", runs)  # fake backend
    assert load_run_record(runs, "Run-01")["llm_backend"] == "fake"
    with pytest.raises(RunConfigError, match="not comparable"):
        run(tmp_path, cli_client(tmp_path), "Run-02", runs)
    assert not (runs / "Run-02").exists()
    run(tmp_path, ToyResponder(), "Run-02", runs)  # same backend: fine
