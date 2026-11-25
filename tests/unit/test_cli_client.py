import json
import subprocess
from pathlib import Path

import pytest

from triage_core.config import MissingApiKeyError, load_settings
from triage_core.llm import cli_client
from triage_core.llm.cli_client import (
    ClaudeCliClient,
    CliError,
    CliUsageLimitError,
    find_claude,
    render_messages,
    tools_schema,
)
from triage_core.llm.client import create_client

MODELS = {"haiku": "claude-haiku-5-5"}
PRICING = {
    "claude-haiku-5-5": {
        "tiers": [
            {
                "max_prompt_tokens": None,
                "input": 1.0,
                "output": 5.0,
                "cache_write": 1.25,
                "cache_read": 0.1,
            }
        ]
    }
}
SYSTEM = [{"type": "text", "text": "# Task\nBe brief."}, {"type": "text", "text": "# Rubric\nr"}]
USER = [{"role": "user", "content": "Input text 한글"}]


def reply(result="OK", **extra):
    data = {
        "is_error": False,
        "result": result,
        "stop_reason": "end_turn",
        "usage": {
            "input_tokens": 10,
            "output_tokens": 5,
            "cache_creation_input_tokens": 100,
            "cache_read_input_tokens": 1000,
        },
        **extra,
    }
    return 0, json.dumps(data, ensure_ascii=False), ""


class Recorder:
    """A runner that records the call and answers from a queue (or a function)."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.calls = []

    def __call__(self, cmd, *, input, env, cwd, timeout):
        system_file = Path(cmd[cmd.index("--system-prompt-file") + 1])
        self.calls.append(
            {
                "cmd": cmd,
                "input": input,
                "env": env,
                "cwd": cwd,
                "timeout": timeout,
                "system": system_file.read_text(encoding="utf-8") if system_file.exists() else None,
                "system_file": system_file,
            }
        )
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(answer, Exception):
            raise answer
        return answer


def make(runner, tmp_path, **kwargs):
    return ClaudeCliClient(
        claude_path="claude",
        models=MODELS,
        pricing=PRICING,
        runner=runner,
        workdir=tmp_path / "work",
        sleep=kwargs.pop("sleep", lambda s: None),
        **kwargs,
    )


def test_plain_call_builds_an_isolated_headless_command(tmp_path):
    runner = Recorder(reply("OK"))
    client = make(runner, tmp_path)
    result = client.create("haiku", SYSTEM, USER, params={"max_tokens": 77})
    call = runner.calls[0]
    cmd = call["cmd"]
    assert cmd[:2] == ["claude", "-p"]
    assert cmd[cmd.index("--model") + 1] == "claude-haiku-5-5"
    assert cmd[cmd.index("--output-format") + 1] == "json"
    assert cmd[cmd.index("--tools") + 1] == ""  # no built-in tools
    for flag in ("--safe-mode", "--no-session-persistence"):
        assert flag in cmd
    assert "--bare" not in cmd  # --bare would require an API key
    assert call["input"] == "Input text 한글"  # the prompt goes through stdin
    assert call["system"] == "# Task\nBe brief.\n\n# Rubric\nr"
    assert not call["system_file"].exists()  # the temp system file is removed
    assert call["cwd"] == str(tmp_path / "work")
    assert call["env"]["CLAUDE_CODE_MAX_OUTPUT_TOKENS"] == str(77 + cli_client.THINKING_HEADROOM)
    assert result.text == "OK" and result.stop_reason == "end_turn" and not result.abnormal


def test_api_keys_never_reach_the_child_process(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-secret")
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "token")
    monkeypatch.setenv("KEEP_ME", "1")
    runner = Recorder(reply())
    make(runner, tmp_path).create("haiku", SYSTEM, USER)
    env = runner.calls[0]["env"]
    assert "ANTHROPIC_API_KEY" not in env and "ANTHROPIC_AUTH_TOKEN" not in env
    assert env["KEEP_ME"] == "1"


def test_usage_cost_and_latency_are_mapped(tmp_path):
    client = make(Recorder(reply()), tmp_path)
    result = client.create("haiku", SYSTEM, USER)
    u = result.usage
    assert (u.input_tokens, u.output_tokens) == (10, 5)
    assert (u.cache_creation_input_tokens, u.cache_read_input_tokens) == (100, 1000)
    expected = (10 * 1.0 + 5 * 5.0 + 100 * 1.25 + 1000 * 0.1) / 1_000_000
    assert result.cost_usd == pytest.approx(expected)
    assert result.model == "claude-haiku-5-5" and result.latency_ms >= 0
    unpriced = ClaudeCliClient(
        claude_path="claude",
        models={"x": "claude-unknown"},
        pricing=PRICING,
        runner=Recorder(reply()),
        workdir=tmp_path / "w2",
    )
    assert unpriced.create("x", SYSTEM, USER).cost_usd is None  # no price -> None, never 0


def test_effort_becomes_a_flag(tmp_path):
    runner = Recorder(reply())
    make(runner, tmp_path).create("haiku", SYSTEM, USER, params={"effort": "low"})
    cmd = runner.calls[0]["cmd"]
    assert cmd[cmd.index("--effort") + 1] == "low"


SCHEMA = {
    "type": "object",
    "properties": {"evidence_score": {"enum": [0, 1, 2]}, "note": {"type": ["string", "null"]}},
    "required": ["evidence_score", "note"],
    "additionalProperties": False,
}


def test_structured_output_uses_the_json_schema_flag_and_parses(tmp_path):
    answer = {"evidence_score": 2, "note": None}
    runner = Recorder(reply("ignored text", structured_output=answer))
    result = make(runner, tmp_path).create("haiku", SYSTEM, USER, output_format=SCHEMA)
    cmd = runner.calls[0]["cmd"]
    assert json.loads(cmd[cmd.index("--json-schema") + 1]) == SCHEMA
    assert result.parsed_json == answer and json.loads(result.text) == answer


def test_structured_output_falls_back_to_the_result_text(tmp_path):
    fenced = '```json\n{"evidence_score": 1, "note": "x"}\n```'
    client = make(Recorder(reply(fenced)), tmp_path)
    assert client.create("haiku", SYSTEM, USER, output_format=SCHEMA).parsed_json == {
        "evidence_score": 1,
        "note": "x",
    }
    broken = make(Recorder(reply("not json")), tmp_path).create(
        "haiku", SYSTEM, USER, output_format=SCHEMA
    )
    assert broken.parsed_json is None and broken.text == "not json"  # LLMStep retries on this


def test_an_oversized_schema_is_refused_before_running(tmp_path):
    runner = Recorder(reply())
    huge = {"type": "object", "properties": {f"f{i}": {"type": "string"} for i in range(3000)}}
    with pytest.raises(CliError, match="too long"):
        make(runner, tmp_path).create("haiku", SYSTEM, USER, output_format=huge)
    assert runner.calls == []


TOOLS = [
    {
        "name": "get_match_record",
        "description": "Look up a match.",
        "input_schema": {
            "type": "object",
            "properties": {"game_id": {"type": "string"}},
            "required": ["game_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_user_profile",
        "description": "Look up a user.",
        "input_schema": {
            "type": "object",
            "properties": {"nickname": {"type": "string"}},
            "required": ["nickname"],
            "additionalProperties": False,
        },
    },
]


def test_tool_calls_are_emulated_as_tool_use_blocks(tmp_path):
    answer = {
        "tool_calls": [
            {"name": "get_match_record", "input": {"game_id": "M1"}},
            {"name": "get_user_profile", "input": {"nickname": "Zed"}},
        ],
        "final_text": None,
    }
    runner = Recorder(reply("", structured_output=answer))
    result = make(runner, tmp_path).create("haiku", SYSTEM, USER, tools=TOOLS)
    call = runner.calls[0]
    assert "# Tool use" in call["system"] and "get_match_record" in call["system"]
    cmd = call["cmd"]
    schema = json.loads(cmd[cmd.index("--json-schema") + 1])
    names = [
        o["properties"]["name"]["enum"][0]
        for o in schema["properties"]["tool_calls"]["items"]["anyOf"]
    ]
    assert names == ["get_match_record", "get_user_profile"]
    assert result.stop_reason == "tool_use" and result.text == ""
    blocks = result.content_blocks
    assert [(b["type"], b["name"], b["input"]) for b in blocks] == [
        ("tool_use", "get_match_record", {"game_id": "M1"}),
        ("tool_use", "get_user_profile", {"nickname": "Zed"}),
    ]
    assert len({b["id"] for b in blocks}) == 2 and all(b["id"].startswith("toolu_") for b in blocks)


def test_no_tool_calls_means_the_final_text(tmp_path):
    answer = {"tool_calls": [], "final_text": "done looking things up"}
    result = make(Recorder(reply("", structured_output=answer)), tmp_path).create(
        "haiku", SYSTEM, USER, tools=TOOLS
    )
    assert result.stop_reason == "end_turn" and result.text == "done looking things up"
    assert result.content_blocks == [{"type": "text", "text": "done looking things up"}]


def test_tools_and_a_schema_together_are_rejected(tmp_path):
    with pytest.raises(CliError, match="not supported"):
        make(Recorder(reply()), tmp_path).create(
            "haiku", SYSTEM, USER, tools=TOOLS, output_format=SCHEMA
        )


def test_tools_schema_has_one_alternative_per_tool():
    schema = tools_schema(TOOLS)
    assert schema["required"] == ["tool_calls", "final_text"]
    assert len(schema["properties"]["tool_calls"]["items"]["anyOf"]) == 2


def test_render_messages_passes_one_user_message_through_and_flattens_a_conversation():
    assert render_messages(USER) == "Input text 한글"
    conversation = [
        {"role": "user", "content": "first"},
        {
            "role": "assistant",
            "content": [
                {
                    "type": "tool_use",
                    "id": "t1",
                    "name": "get_match_record",
                    "input": {"game_id": "M1"},
                }
            ],
        },
        {
            "role": "user",
            "content": [{"type": "tool_result", "tool_use_id": "t1", "content": '{"found": true}'}],
        },
    ]
    text = render_messages(conversation)
    assert text.startswith("Conversation so far:")
    assert (
        "[assistant]" in text
        and "called tool get_match_record" in text
        and '{"found": true}' in text
    )
    assert text.endswith("Write the assistant's next reply.")


def test_transient_failures_are_retried_with_backoff(tmp_path):
    sleeps = []
    runner = Recorder((1, "", "boom"), subprocess.TimeoutExpired("claude", 1), reply("OK"))
    client = make(runner, tmp_path, sleep=sleeps.append)
    result = client.create("haiku", SYSTEM, USER)
    assert result.text == "OK" and result.retries == 2 and sleeps == [1, 2]


def test_gives_up_after_max_retries(tmp_path):
    runner = Recorder((1, "", "still broken"))
    with pytest.raises(CliError, match="still broken"):
        make(runner, tmp_path, max_retries=1).create("haiku", SYSTEM, USER)
    assert len(runner.calls) == 2


def test_a_usage_limit_is_not_retried(tmp_path):
    limit = json.dumps({"is_error": True, "result": "5-hour limit reached ∙ resets 7pm"})
    runner = Recorder((1, limit, ""))
    with pytest.raises(CliUsageLimitError, match="limit reached"):
        make(runner, tmp_path).create("haiku", SYSTEM, USER)
    assert len(runner.calls) == 1


def test_hitting_the_output_cap_is_a_max_tokens_result_and_is_not_retried(tmp_path):
    message = "API Error: Claude's response exceeded the 1200 output token maximum."
    runner = Recorder((1, json.dumps({"is_error": True, "result": message}), ""))
    result = make(runner, tmp_path).create("haiku", SYSTEM, USER, output_format=SCHEMA)
    assert len(runner.calls) == 1
    assert result.stop_reason == "max_tokens" and result.abnormal
    assert result.parsed_json is None and result.text == ""
    stderr_only = Recorder((1, "", message))
    assert make(stderr_only, tmp_path).create("haiku", SYSTEM, USER).stop_reason == "max_tokens"


def test_error_results_and_garbage_output_raise(tmp_path):
    bad = json.dumps({"is_error": True, "result": "something failed"})
    with pytest.raises(CliError, match="something failed"):
        make(Recorder((0, bad, "")), tmp_path, max_retries=0).create("haiku", SYSTEM, USER)
    with pytest.raises(CliError):
        make(Recorder((0, "not json at all", "")), tmp_path, max_retries=0).create(
            "haiku", SYSTEM, USER
        )


def test_count_tokens_is_an_offline_estimate(tmp_path):
    n = make(Recorder(reply()), tmp_path).count_tokens("haiku", SYSTEM, USER)
    assert isinstance(n, int) and n > 0


def test_find_claude_uses_the_env_override_then_fails_clearly(tmp_path, monkeypatch):
    exe = tmp_path / "claude.exe"
    exe.write_text("", encoding="utf-8")
    monkeypatch.setenv("TRIAGE_CLAUDE_CLI", str(exe))
    assert find_claude() == str(exe)
    monkeypatch.delenv("TRIAGE_CLAUDE_CLI")
    monkeypatch.setattr(cli_client.shutil, "which", lambda name: None)
    monkeypatch.setattr(cli_client.Path, "home", lambda: tmp_path / "nohome")
    with pytest.raises(CliError, match="not found"):
        find_claude()


def test_default_backend_is_the_cli_and_needs_no_key(monkeypatch, tmp_path):
    for name in ("ANTHROPIC_API_KEY", "TRIAGE_FAKE_LLM", "TRIAGE_LLM_BACKEND"):
        monkeypatch.delenv(name, raising=False)
    env_file = tmp_path / ".env"
    settings = load_settings(env_file)
    assert settings.backend == "claude-cli" and settings.api_key is None
    monkeypatch.setenv("TRIAGE_LLM_BACKEND", "")  # empty value also means the default
    assert load_settings(env_file).backend == "claude-cli"


def test_api_backend_is_opt_in_and_requires_a_key(monkeypatch, tmp_path):
    for name in ("ANTHROPIC_API_KEY", "TRIAGE_FAKE_LLM"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("TRIAGE_LLM_BACKEND", "api")
    env_file = tmp_path / ".env"
    with pytest.raises(MissingApiKeyError, match="TRIAGE_LLM_BACKEND=api"):
        load_settings(env_file)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    settings = load_settings(env_file)
    assert settings.backend == "api" and settings.api_key == "sk-ant-test"
    monkeypatch.setenv("TRIAGE_LLM_BACKEND", "carrier-pigeon")
    with pytest.raises(ValueError, match="TRIAGE_LLM_BACKEND"):
        load_settings(env_file)


def test_create_client_returns_the_cli_client_and_fake_still_wins(monkeypatch, tmp_path):
    exe = tmp_path / "claude.exe"
    exe.write_text("", encoding="utf-8")
    monkeypatch.setenv("TRIAGE_CLAUDE_CLI", str(exe))
    from triage_core.config import Settings
    from triage_core.llm.client import FakeLLMClient

    cli = create_client(Settings(api_key=None, fake_llm=False, backend="claude-cli"), models=MODELS)
    assert isinstance(cli, ClaudeCliClient)
    fake = create_client(Settings(api_key=None, fake_llm=True, backend="claude-cli"), models=MODELS)
    assert isinstance(fake, FakeLLMClient)
