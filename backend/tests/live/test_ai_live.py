"""Real calls to Azure AI Foundry with the settings in .env (a few tokens each).

Run with:  scripts\test.ps1 -Live
Skipped automatically while AI_PROVIDER=fake.
"""

from __future__ import annotations

import pytest
from pydantic import BaseModel

pytestmark = pytest.mark.live


@pytest.fixture(scope="module")
def gateway():
    from app.ai.gateway import build_gateway
    from app.core.config import get_settings

    get_settings.cache_clear()
    settings = get_settings()
    if settings.ai_provider != "foundry":
        pytest.skip("AI_PROVIDER is not 'foundry' in .env")
    problems = settings.ai_config_problems()
    if problems:
        pytest.fail("AI settings incomplete: " + "; ".join(problems))
    return build_gateway(settings)


def test_live_chat(gateway):
    from app.ai.prompts import load_prompt

    prompt = load_prompt("connection_check")
    result = gateway.generate(prompt.render(word="OK"), max_tokens=16, purpose="live_test")
    assert "ok" in result.text.lower()
    assert result.usage.tokens_in > 0 and result.usage.tokens_out > 0
    assert result.usage.model == gateway.settings.ai_chat_deployment


class Capital(BaseModel):
    country: str
    capital: str


def test_live_structured_output(gateway):
    result = gateway.generate_structured(
        Capital, "What is the capital of India?", max_tokens=100, purpose="live_test"
    )
    assert "delhi" in result.data.capital.lower()


def test_live_embeddings(gateway):
    if not gateway.settings.ai_embed_deployment:
        pytest.skip("AI_EMBED_DEPLOYMENT is not set")
    result = gateway.embed(["MBA admission enquiry", "Online MBA fees"], purpose="live_test")
    assert len(result.vectors) == 2
    assert all(len(v) == 1536 for v in result.vectors)
