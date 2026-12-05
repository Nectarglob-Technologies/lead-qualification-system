"""The connection check (shared by the admin endpoint and scripts\\ai_check.ps1)."""

from __future__ import annotations

from scripts import ai_check, check_env
from tests.ai.helpers import FOUNDRY, FakeStatusError, MemoryRedis, ScriptedChat, ai_settings

from app.ai.check import endpoint_host, run_check, status_summary
from app.ai.cost import DailyBudget
from app.ai.gateway import AIGateway, build_gateway


def offline_gateway(settings=None, **kwargs):
    settings = settings or ai_settings()
    return AIGateway(settings, budget=DailyBudget(None, client=MemoryRedis()), **kwargs)


def test_check_with_the_fake_provider_passes():
    results = run_check(offline_gateway())
    assert set(results) == {"chat", "embed"}
    assert results["chat"].ok and "OK" in results["chat"].detail
    assert results["embed"].ok and results["embed"].detail == "1536 dimensions"


def test_check_only_one_part():
    assert set(run_check(offline_gateway(), "chat")) == {"chat"}
    assert set(run_check(offline_gateway(), "embed")) == {"embed"}


def test_check_reports_failures_without_raising():
    gateway = offline_gateway(
        ai_settings(ai_max_retries=0), chat_provider=ScriptedChat(FakeStatusError(404))
    )
    result = run_check(gateway, "chat")["chat"]
    assert not result.ok
    assert result.error_code == "ai_not_found"
    assert "deployment was not found" in result.detail


def test_check_names_missing_settings():
    result = run_check(build_gateway(ai_settings(ai_provider="foundry")), "chat")["chat"]
    assert result.error_code == "ai_config"
    assert "AZURE_AI_ENDPOINT" in result.detail


def test_status_summary_has_no_secrets():
    settings = ai_settings(**FOUNDRY)
    summary = status_summary(settings, offline_gateway(settings))
    assert summary["endpoint_host"] == "lq-test.services.ai.azure.com"
    assert summary["api_key_set"] is True
    assert "test-key-value" not in str(summary)
    assert summary["spent_today_inr"] == 0
    assert endpoint_host("") is None


def test_ai_check_script_with_fake_provider(monkeypatch, capsys):
    monkeypatch.setattr("app.core.config.get_settings", lambda: ai_settings())
    monkeypatch.setattr(
        "app.ai.gateway.build_gateway", lambda s: offline_gateway(s)
    )  # no Memurai needed
    assert ai_check.main(["--part", "both"]) == 0
    out = capsys.readouterr().out
    assert "[WARN] Provider" in out and "AI check passed." in out
    assert out.isascii()


def test_check_env_ai_line():
    assert check_env.ai_settings_status(ai_settings())[0] is None
    ok, detail = check_env.ai_settings_status(ai_settings(ai_provider="foundry"))
    assert ok is False and "AZURE_AI_ENDPOINT" in detail
    ok, detail = check_env.ai_settings_status(ai_settings(**FOUNDRY))
    assert ok is True and "claude-lq" in detail and "embed-lq" in detail
    assert "openai" in check_env.REQUIRED_PACKAGES and "anthropic" in check_env.REQUIRED_PACKAGES
