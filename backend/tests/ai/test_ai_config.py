"""AI settings: defaults, endpoint clean-up, and what is missing for real calls."""

from __future__ import annotations

from decimal import Decimal

import pytest
from pydantic import ValidationError
from tests.ai.helpers import FOUNDRY, ai_settings


def test_defaults_are_offline_and_safe():
    s = ai_settings()
    assert s.ai_provider == "fake"
    assert s.ai_config_problems() == []
    assert s.ai_timeout_seconds == 30
    assert s.ai_max_retries == 2
    assert s.ai_daily_budget_inr is None
    assert s.ai_price_chat_input_inr == Decimal(0)


@pytest.mark.parametrize(
    "pasted",
    [
        "https://lq.services.ai.azure.com",
        "https://lq.services.ai.azure.com/",
        "https://lq.services.ai.azure.com/anthropic",
        "https://lq.services.ai.azure.com/anthropic/v1/messages",
        "https://lq.services.ai.azure.com/openai/v1/",
        "https://lq.services.ai.azure.com/models",
        "  https://lq.services.ai.azure.com/anthropic/  ",
    ],
)
def test_endpoint_is_reduced_to_the_resource_address(pasted):
    assert ai_settings(azure_ai_endpoint=pasted).azure_ai_endpoint == (
        "https://lq.services.ai.azure.com"
    )


def test_complete_foundry_settings_have_no_problems():
    assert ai_settings(**FOUNDRY).ai_config_problems() == []


def test_missing_foundry_settings_are_listed():
    problems = ai_settings(ai_provider="foundry").ai_config_problems()
    assert any("AZURE_AI_ENDPOINT" in p for p in problems)
    assert any("AZURE_AI_API_KEY" in p for p in problems)
    assert any("AI_CHAT_DEPLOYMENT" in p for p in problems)


def test_endpoint_must_be_https():
    s = ai_settings(**{**FOUNDRY, "azure_ai_endpoint": "http://lq.services.ai.azure.com"})
    assert any("https://" in p for p in s.ai_config_problems())


def test_claude_needs_the_foundry_address_not_the_openai_one():
    s = ai_settings(**{**FOUNDRY, "azure_ai_endpoint": "https://lq.openai.azure.com"})
    assert any("services.ai.azure.com" in p for p in s.ai_config_problems())
    gpt = ai_settings(
        **{**FOUNDRY, "azure_ai_endpoint": "https://lq.openai.azure.com", "ai_chat_api": "openai"}
    )
    assert gpt.ai_config_problems() == []


def test_empty_budget_and_prices_from_env_file_are_accepted():
    s = ai_settings(ai_daily_budget_inr="", ai_price_embed_inr="  ")
    assert s.ai_daily_budget_inr is None
    assert s.ai_price_embed_inr == Decimal(0)
    assert ai_settings(ai_daily_budget_inr="250.50").ai_daily_budget_inr == Decimal("250.50")


def test_invalid_values_are_rejected():
    with pytest.raises(ValidationError):
        ai_settings(ai_provider="openai")
    with pytest.raises(ValidationError):
        ai_settings(ai_max_retries=9)
    with pytest.raises(ValidationError):
        ai_settings(ai_daily_budget_inr="-5")


def test_api_key_is_never_shown():
    s = ai_settings(**FOUNDRY)
    assert "test-key-value" not in repr(s)
    assert "test-key-value" not in str(s.model_dump())
