"""Prompt templates and INR cost arithmetic."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import pytest
from tests.ai.helpers import MemoryRedis

from app.ai.cost import DailyBudget, cost_inr, india_day
from app.ai.prompts import PromptError, available_prompts, load_prompt, parse_prompt


def test_connection_check_prompt():
    prompt = load_prompt("connection_check")
    assert prompt.ref == "connection_check@1"
    assert prompt.placeholders == {"word"}
    assert "single word OK" in prompt.render(word="OK")
    assert "connection_check" in available_prompts()


def test_missing_values_and_unknown_prompts_are_errors():
    with pytest.raises(PromptError, match="word"):
        load_prompt("connection_check").render()
    with pytest.raises(PromptError):
        load_prompt("does_not_exist")
    with pytest.raises(PromptError):
        load_prompt("../secrets")


def test_prompt_file_format():
    prompt = parse_prompt(
        "demo", "---\r\nversion: 3\r\ndescription: Demo\r\n---\r\nHi ${name}, cost $$5\r\n"
    )
    assert (prompt.version, prompt.description) == ("3", "Demo")
    assert prompt.render(name="Asha") == "Hi Asha, cost $5\n"
    with pytest.raises(PromptError):
        parse_prompt("x", "no header")
    with pytest.raises(PromptError):
        parse_prompt("x", "---\ndescription: no version\n---\ntext")


def test_cost_in_inr():
    assert cost_inr(1_000_000, 0, Decimal("250")) == Decimal("250.0000")
    assert cost_inr(1234, 567, Decimal("250"), Decimal("1250")) == Decimal("1.0173")
    assert cost_inr(10, 10, Decimal(0), Decimal(0)) == Decimal("0.0000")


def test_india_date_changes_at_india_midnight():
    assert india_day(datetime(2026, 11, 20, 18, 29, tzinfo=UTC)) == "20261120"
    assert india_day(datetime(2026, 11, 20, 18, 30, tzinfo=UTC)) == "20261121"


def test_budget_without_cap_still_counts_spend():
    redis = MemoryRedis()
    budget = DailyBudget(None, client=redis)
    budget.check()  # never raises
    budget.add(Decimal("1.5"))
    budget.add(Decimal("0"))  # ignored
    assert budget.spent_today() == Decimal("1.5")
    key = next(iter(redis.data))
    assert key.startswith("lq:ai:spend:") and redis.ttl[key] == 3 * 24 * 3600


def test_budget_reports_unknown_spend_when_memurai_is_down():
    budget = DailyBudget(Decimal("10"), client=MemoryRedis(fail=True))
    assert budget.spent_today() is None
    budget.check()
    budget.add(Decimal("1"))  # logged, not raised
