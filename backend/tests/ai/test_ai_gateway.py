"""The gateway: retries, structured output with one repair, embeddings, cost, cap, logging."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from pydantic import BaseModel
from tests.ai.helpers import (
    FOUNDRY,
    APITimeoutError,
    FakeStatusError,
    MemoryRedis,
    ScriptedChat,
    ScriptedEmbed,
    ai_settings,
)

from app.ai.cost import DailyBudget
from app.ai.errors import AIError
from app.ai.gateway import BACKOFF_MAX_SECONDS, AIGateway, build_gateway
from app.ai.types import Message, ProviderReply


class Answer(BaseModel):
    intent: str
    score: int


def make_gateway(chat=None, embed=None, budget=None, **settings):
    sleeps: list[float] = []
    gateway = AIGateway(
        ai_settings(**settings),
        chat_provider=chat,
        embed_provider=embed,
        budget=budget or DailyBudget(None, client=MemoryRedis()),
        sleep=sleeps.append,
        jitter=lambda: 0.5,
    )
    return gateway, sleeps


# --- plain text --------------------------------------------------------------------------
def test_generate_returns_text_and_usage():
    chat = ScriptedChat("Hello there")
    gateway, _ = make_gateway(chat, ai_price_chat_input_inr="100", ai_price_chat_output_inr="400")
    result = gateway.generate("Hi", system="Be brief", purpose="test", prompt_ref="p@1")
    assert result.text == "Hello there"
    assert result.prompt == "p@1"
    usage = result.usage
    assert (usage.api, usage.model, usage.tokens_in, usage.tokens_out) == (
        "anthropic",
        "claude-lq",
        100,
        20,
    )
    assert usage.cost_inr == Decimal("0.0180")  # 100*100/1e6 + 20*400/1e6
    assert usage.attempts == 1
    call = chat.calls[0]
    assert call.system == "Be brief"
    assert call.messages == [Message("user", "Hi")]
    assert call.max_tokens == 1024


def test_message_list_and_overrides_are_passed_through():
    chat = ScriptedChat("ok")
    gateway, _ = make_gateway(chat)
    history = [Message("user", "a"), Message("assistant", "b"), Message("user", "c")]
    gateway.generate(history, max_tokens=50, temperature=0.1)
    assert chat.calls[0].messages == history
    assert chat.calls[0].max_tokens == 50
    assert chat.calls[0].temperature == 0.1


def test_empty_input_is_a_programming_error():
    gateway, _ = make_gateway(ScriptedChat())
    with pytest.raises(ValueError):
        gateway.generate([])
    with pytest.raises(ValueError):
        gateway.embed(["ok", "  "])


# --- retries -----------------------------------------------------------------------------
def test_temporary_errors_are_retried_with_backoff():
    chat = ScriptedChat(FakeStatusError(503), APITimeoutError("slow"), "finally")
    gateway, sleeps = make_gateway(chat)
    result = gateway.generate("Hi")
    assert result.text == "finally"
    assert result.usage.attempts == 3
    assert sleeps == [1.0, 2.0]  # 1s then 2s (jitter fixed at 1.0x)


def test_retry_after_from_the_provider_is_respected_and_capped():
    chat = ScriptedChat(
        FakeStatusError(429, headers={"retry-after": "3"}),
        FakeStatusError(429, headers={"retry-after": "500"}),
        "ok",
    )
    gateway, sleeps = make_gateway(chat)
    gateway.generate("Hi")
    assert sleeps == [3.0, BACKOFF_MAX_SECONDS]


def test_gives_up_after_the_configured_retries():
    chat = ScriptedChat(FakeStatusError(503), FakeStatusError(503), FakeStatusError(503), "late")
    gateway, sleeps = make_gateway(chat)
    with pytest.raises(AIError) as info:
        gateway.generate("Hi")
    assert info.value.kind == "unavailable"
    assert len(chat.calls) == 3  # 1 try + 2 retries
    assert len(sleeps) == 2


def test_no_retries_when_set_to_zero():
    chat = ScriptedChat(FakeStatusError(503), "ok")
    gateway, sleeps = make_gateway(chat, ai_max_retries=0)
    with pytest.raises(AIError):
        gateway.generate("Hi")
    assert sleeps == []


@pytest.mark.parametrize("status", [400, 401, 403, 404])
def test_permanent_errors_fail_at_once(status):
    chat = ScriptedChat(FakeStatusError(status), "never")
    gateway, sleeps = make_gateway(chat)
    with pytest.raises(AIError):
        gateway.generate("Hi")
    assert len(chat.calls) == 1 and sleeps == []


# --- structured output --------------------------------------------------------------------
def test_structured_output_is_validated():
    chat = ScriptedChat('{"intent": "interested", "score": 8}')
    gateway, _ = make_gateway(chat)
    result = gateway.generate_structured(Answer, "Reply text", system="Extract the intent.")
    assert result.data == Answer(intent="interested", score=8)
    system = chat.calls[0].system
    assert system.startswith("Extract the intent.")
    assert "JSON Schema" in system
    assert chat.calls[0].json_output is True


def test_structured_output_gets_one_repair_attempt():
    chat = ScriptedChat("I think they are interested!", '{"intent": "interested", "score": 7}')
    gateway, _ = make_gateway(chat)
    result = gateway.generate_structured(Answer, "Reply text")
    assert result.data.score == 7
    second = chat.calls[1].messages
    assert second[-2] == Message("assistant", "I think they are interested!")
    assert "could not be used" in second[-1].content
    assert result.usage.tokens_in == 200 and result.usage.attempts == 2


def test_structured_output_fails_after_the_repair():
    chat = ScriptedChat('{"intent": 1}', '{"score": "high"}')
    gateway, _ = make_gateway(chat)
    with pytest.raises(AIError) as info:
        gateway.generate_structured(Answer, "Reply text")
    assert info.value.kind == "invalid_output"
    assert info.value.status_code == 502


def test_fake_provider_gives_valid_structured_answers():
    gateway = build_gateway(ai_settings())
    result = gateway.generate_structured(Answer, "anything")
    assert isinstance(result.data, Answer)
    assert result.usage.api == "fake" and result.usage.cost_inr == Decimal(0)


# --- embeddings --------------------------------------------------------------------------
def test_embeddings_are_batched_and_costed():
    embed = ScriptedEmbed()
    gateway, _ = make_gateway(embed=embed, ai_price_embed_inr="2")
    result = gateway.embed([f"text {i}" for i in range(300)], purpose="kb")
    assert [len(b) for b in embed.batches] == [256, 44]
    assert len(result.vectors) == 300 and len(result.vectors[0]) == 1536
    assert result.usage.tokens_in == 1500
    assert result.usage.cost_inr == Decimal("0.0030")
    assert result.usage.attempts == 2


def test_embeddings_retry_temporary_errors():
    embed = ScriptedEmbed(FakeStatusError(429))
    gateway, sleeps = make_gateway(embed=embed)
    assert len(gateway.embed("one").vectors) == 1
    assert len(sleeps) == 1


def test_fake_embeddings_work_offline():
    result = build_gateway(ai_settings()).embed(["hello", "world"])
    assert len(result.vectors) == 2 and len(result.vectors[0]) == 1536


# --- configuration -----------------------------------------------------------------------
def test_missing_foundry_settings_fail_the_call_not_the_startup():
    gateway = build_gateway(ai_settings(ai_provider="foundry"))  # creating it is fine
    with pytest.raises(AIError) as info:
        gateway.generate("Hi")
    assert info.value.kind == "config"
    assert "AZURE_AI_ENDPOINT" in info.value.detail
    assert info.value.status_code == 503


def test_embeddings_need_their_own_deployment():
    settings = {**FOUNDRY, "ai_embed_deployment": ""}
    with pytest.raises(AIError) as info:
        build_gateway(ai_settings(**settings)).embed("x")
    assert "AI_EMBED_DEPLOYMENT" in info.value.detail


def test_foundry_settings_choose_the_provider():
    claude = build_gateway(ai_settings(**FOUNDRY)).chat_provider
    assert (claude.api, claude.model) == ("anthropic", "claude-lq")
    gpt = build_gateway(ai_settings(**{**FOUNDRY, "ai_chat_api": "openai"})).chat_provider
    assert gpt.api == "openai"
    embed = build_gateway(ai_settings(**FOUNDRY)).embed_provider
    assert (embed.api, embed.model) == ("openai", "embed-lq")


# --- daily cap ---------------------------------------------------------------------------
def fixed_now():
    return datetime(2026, 11, 21, 6, 30, tzinfo=UTC)  # 12:00 in India


def test_spend_is_counted_and_the_cap_stops_calls():
    redis = MemoryRedis()
    budget = DailyBudget(Decimal("0.03"), client=redis, now=fixed_now)
    chat = ScriptedChat("a", "b", "c")
    gateway, _ = make_gateway(
        chat, budget=budget, ai_price_chat_input_inr="100", ai_price_chat_output_inr="400"
    )
    gateway.generate("1")  # 0.018
    gateway.generate("2")  # 0.036 -> over the cap now
    assert redis.data["lq:ai:spend:20261121"] == pytest.approx(0.036)
    with pytest.raises(AIError) as info:
        gateway.generate("3")
    assert info.value.kind == "budget_exceeded"
    assert info.value.status_code == 429
    assert info.value.headers["Retry-After"] == str(12 * 3600)  # until midnight in India
    assert len(chat.calls) == 2


def test_cap_fails_open_when_memurai_is_down(caplog):
    budget = DailyBudget(Decimal("0.01"), client=MemoryRedis(fail=True))
    gateway, _ = make_gateway(ScriptedChat("ok"), budget=budget, ai_price_chat_input_inr="100")
    with caplog.at_level(logging.WARNING, logger="app.ai.cost"):
        assert gateway.generate("Hi").text == "ok"
    assert "Memurai unavailable" in caplog.text


# --- logging -----------------------------------------------------------------------------
def test_logs_have_usage_but_never_prompt_or_reply(caplog):
    chat = ScriptedChat(
        FakeStatusError(503, "upstream failed for rahul@example.com"),
        ProviderReply("SECRET-REPLY", 10, 2, "claude-lq", "end_turn"),
    )
    gateway, _ = make_gateway(chat)
    with caplog.at_level(logging.INFO, logger="app.ai"):
        gateway.generate("SECRET-PROMPT student 9876543210", system="SECRET-SYSTEM", purpose="t")
    text = caplog.text
    assert "AI chat ok purpose=t api=anthropic model=claude-lq" in text
    assert "tokens_in=10 tokens_out=2" in text
    for secret in ("SECRET-PROMPT", "SECRET-REPLY", "SECRET-SYSTEM", "9876543210"):
        assert secret not in text
    assert "rahul@example.com" not in text
