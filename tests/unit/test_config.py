import pytest

from triage_core.config import (
    MissingApiKeyError,
    compute_cost,
    load_models,
    load_pricing,
    load_settings,
)
from triage_core.usage import TokenUsage

PRICING = load_pricing()


def test_sonnet_cost_sums_four_token_kinds():
    usage = TokenUsage(
        input_tokens=1_000_000,
        output_tokens=1_000_000,
        cache_creation_input_tokens=1_000_000,
        cache_read_input_tokens=1_000_000,
    )
    # 2.00 + 10.00 + 2.50 + 0.10
    assert compute_cost("claude-sonnet-5-5", usage, PRICING) == pytest.approx(14.60)


def test_haiku_uses_low_tier_at_100k_prompt_tokens():
    usage = TokenUsage(input_tokens=100_000, output_tokens=1_000_000)
    # input 100k * 0.10/1M = 0.01, output 1M * 0.50/1M = 0.50
    assert compute_cost("claude-haiku-5-5", usage, PRICING) == pytest.approx(0.51)


def test_haiku_uses_high_tier_above_100k_prompt_tokens():
    usage = TokenUsage(input_tokens=100_001, output_tokens=1_000_000)
    assert compute_cost("claude-haiku-5-5", usage, PRICING) == pytest.approx(
        100_001 * 0.50 / 1_000_000 + 2.50
    )


def test_haiku_tier_counts_cache_tokens_in_prompt_total():
    usage = TokenUsage(
        input_tokens=50_000,
        output_tokens=0,
        cache_creation_input_tokens=30_000,
        cache_read_input_tokens=30_000,
    )
    # prompt total 110k -> high tier
    expected = (50_000 * 0.50 + 30_000 * 0.625 + 30_000 * 0.05) / 1_000_000
    assert compute_cost("claude-haiku-5-5", usage, PRICING) == pytest.approx(expected)


def test_unknown_model_cost_is_none_not_zero():
    usage = TokenUsage(input_tokens=10, output_tokens=10)
    assert compute_cost("claude-unknown", usage, PRICING) is None


def test_default_models_resolve_aliases():
    models = load_models()
    assert models["haiku"] == "claude-haiku-5-5"
    assert models["sonnet"] == "claude-sonnet-5-5"


def test_project_models_yaml_overrides_default(tmp_path):
    (tmp_path / "models.yaml").write_text("haiku: claude-custom\n", encoding="utf-8")
    models = load_models(tmp_path)
    assert models["haiku"] == "claude-custom"


def test_settings_missing_api_key_raises_for_the_api_backend(monkeypatch, tmp_path):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("TRIAGE_FAKE_LLM", raising=False)
    monkeypatch.setenv("TRIAGE_LLM_BACKEND", "api")
    with pytest.raises(MissingApiKeyError):
        load_settings(env_file=tmp_path / "none.env")


def test_settings_fake_mode_needs_no_key(monkeypatch, tmp_path):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("TRIAGE_FAKE_LLM", "1")
    settings = load_settings(env_file=tmp_path / "none.env")
    assert settings.fake_llm is True
    assert settings.api_key is None


def test_settings_reads_key_from_env(monkeypatch, tmp_path):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.delenv("TRIAGE_FAKE_LLM", raising=False)
    settings = load_settings(env_file=tmp_path / "none.env")
    assert settings.api_key == "sk-test"
    assert settings.fake_llm is False
