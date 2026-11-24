"""Real Claude Code CLI smoke tests. Run by hand:

    $env:TRIAGE_LLM_BACKEND = "claude-cli"; pytest -m live tests/live/test_live_cli.py

They use the plan login (a few small calls), never an API key. Skipped unless the backend is
selected, so a plain `pytest -m live` does not spend plan usage by accident.
"""

import os

import pytest
from pydantic import BaseModel

from triage_core.llm.cli_client import ClaudeCliClient, CliError, find_claude
from triage_core.schemas import to_api_schema

pytestmark = pytest.mark.live

SYSTEM = [{"type": "text", "text": "You are terse."}]


@pytest.fixture(scope="module")
def client() -> ClaudeCliClient:
    if os.environ.get("TRIAGE_LLM_BACKEND") != "claude-cli":
        pytest.skip("set TRIAGE_LLM_BACKEND=claude-cli to run the CLI smoke tests")
    try:
        find_claude()
    except CliError as exc:
        pytest.skip(str(exc))
    return ClaudeCliClient()


class Verdict(BaseModel):
    evidence_score: int
    priority: str
    note: str | None


def test_plain_call_and_the_api_key_is_not_passed_on(client, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-not-a-real-key")  # must be scrubbed
    result = client.create(
        "haiku", SYSTEM, [{"role": "user", "content": "Reply with the word OK."}]
    )
    assert "ok" in result.text.lower() and result.stop_reason == "end_turn"
    assert result.usage.output_tokens > 0 and result.latency_ms > 0


def test_structured_output_is_parsed(client):
    result = client.create(
        "haiku",
        SYSTEM,
        [{"role": "user", "content": "Aimbot report, headshot rate 0.9. Give a verdict."}],
        output_format=to_api_schema(Verdict),
        params={"max_tokens": 600},
    )
    assert result.parsed_json is not None, result.text
    Verdict.model_validate(result.parsed_json)


def test_tool_calls_are_emulated(client):
    tools = [
        {
            "name": "get_match_record",
            "description": "Look up a match by game id.",
            "input_schema": {
                "type": "object",
                "properties": {"game_id": {"type": "string"}},
                "required": ["game_id"],
                "additionalProperties": False,
            },
        }
    ]
    result = client.create(
        "haiku",
        [{"type": "text", "text": "Call get_match_record for the game id the user gives."}],
        [{"role": "user", "content": "game id: M-261021-0046"}],
        tools=tools,
        params={"max_tokens": 400},
    )
    assert result.stop_reason == "tool_use"
    call = next(b for b in result.content_blocks if b["type"] == "tool_use")
    assert call["name"] == "get_match_record" and call["input"]["game_id"] == "M-261021-0046"
