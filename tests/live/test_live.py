"""Real API smoke tests (SPEC §10). Run by hand: `pytest -m live` with ANTHROPIC_API_KEY set.

They are skipped without a key or in fake mode. Cost is a few cents at most (Haiku, short outputs,
one ~5k-token prefix sent twice). What they settle, besides "the client works":
  - output_config.format accepts our converted schemas (integer enum, nested objects, nullable)
  - count_tokens works for the chosen model
  - the static-prefix cache is actually read on the second call (cache_read_input_tokens > 0)
"""

import uuid
from typing import Literal

import pytest
from pydantic import BaseModel

from triage_core.config import MissingApiKeyError, load_settings
from triage_core.llm.client import LLMClient
from triage_core.schemas import to_api_schema

pytestmark = pytest.mark.live


@pytest.fixture(scope="module")
def client() -> LLMClient:
    try:
        settings = load_settings()
    except MissingApiKeyError:
        pytest.skip("ANTHROPIC_API_KEY is not set")
    if settings.fake_llm:
        pytest.skip("TRIAGE_FAKE_LLM=1 (fake mode)")
    return LLMClient(api_key=settings.api_key)


def system(text: str, *, cache: bool = False) -> list[dict]:
    block: dict = {"type": "text", "text": text}
    if cache:
        block["cache_control"] = {"type": "ephemeral"}
    return [block]


def test_haiku_plain_call_returns_usage_latency_and_cost(client):
    result = client.create(
        "haiku",
        system("You answer with a single word."),
        [{"role": "user", "content": "Reply with the word OK."}],
        params={"max_tokens": 20},
    )
    assert "ok" in result.text.lower()
    assert result.stop_reason == "end_turn" and not result.abnormal
    assert result.usage.input_tokens > 0 and result.usage.output_tokens > 0
    assert result.latency_ms > 0
    assert result.cost_usd is not None and result.cost_usd > 0  # model is in pricing.yaml


class Check(BaseModel):
    claim: str
    fact: str | None
    verdict: Literal["supported", "contradicted", "unverifiable"]


class Verdict(BaseModel):
    evidence_score: Literal[0, 1, 2]  # an integer enum, as game-report-triage's Score uses
    priority: Literal["P1", "P2", "P3", "P4"]
    checks: list[Check]
    note: str | None


def test_structured_output_accepts_the_converted_schema(client):
    result = client.create(
        "haiku",
        system("Classify the report. Use null for a missing note."),
        [
            {
                "role": "user",
                "content": "Report: the player used an aimbot, the record shows 0.9 headshots.",
            }
        ],
        output_format=to_api_schema(Verdict),
        params={"max_tokens": 400},
    )
    assert result.parsed_json is not None, result.text
    parsed = Verdict.model_validate(result.parsed_json)
    assert parsed.evidence_score in (0, 1, 2) and parsed.priority in ("P1", "P2", "P3", "P4")
    assert result.stop_reason == "end_turn"


def test_count_tokens_returns_a_positive_integer(client):
    count = client.count_tokens(
        "haiku", system("You are terse."), [{"role": "user", "content": "Count my tokens."}]
    )
    assert isinstance(count, int) and count > 0


def long_prefix() -> str:
    """~5k tokens of static text, unique per run so a stale cache entry cannot fake a hit."""
    salt = uuid.uuid4().hex
    body = " ".join(f"Rule {i}: keep answers short and factual." for i in range(1, 600))
    return f"# Task\nsalt={salt}\n{body}"


def test_same_static_prefix_is_read_from_cache_on_the_second_call(client):
    prefix = long_prefix()
    questions = ["Reply with the word ONE.", "Reply with the word TWO."]
    usages = []
    for question in questions:  # sequential: an entry is readable only after the first response
        result = client.create(
            "haiku",
            system(prefix, cache=True),
            [{"role": "user", "content": question}],
            params={"max_tokens": 16},
        )
        usages.append(result.usage)
    first, second = usages
    detail = f"first={first}, second={second}"
    assert first.cache_creation_input_tokens > 0, (
        "no cache write: prefix below the minimum? " + detail
    )
    assert second.cache_read_input_tokens > 0, "no cache read on the second call: " + detail
    assert second.input_tokens < first.input_tokens + first.cache_creation_input_tokens
