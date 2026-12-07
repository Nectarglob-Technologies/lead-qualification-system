"""Email settings fail closed: off by default, problems listed without secret values."""

from app.core.config import Settings

READY = dict(
    email_enabled=True,
    graph_tenant_id="tenant",
    graph_client_id="client",
    graph_client_secret="secret-value-not-printed",
    email_mailbox="you@yangpoo.com",
    email_link_secret="l" * 40,
)


def test_email_is_off_by_default():
    settings = Settings(_env_file=None)
    assert settings.email_enabled is False and settings.email_live_send_enabled is False
    assert settings.email_config_problems() == []
    assert settings.email_read_folder == "LQA"
    assert settings.email_daily_limit == 500
    assert "EMAIL_ENABLED is false" in settings.email_live_send_problems()


def test_missing_settings_are_named_and_secrets_never_shown():
    settings = Settings(_env_file=None, email_enabled=True, graph_client_secret="topsecret")
    problems = " ".join(settings.email_config_problems())
    for name in ("GRAPH_TENANT_ID", "GRAPH_CLIENT_ID", "EMAIL_MAILBOX", "EMAIL_LINK_SECRET"):
        assert name in problems
    assert "topsecret" not in problems


def test_live_sending_outside_production_needs_test_recipients():
    settings = Settings(
        _env_file=None, app_env="development", email_live_send_enabled=True, **READY
    )
    assert settings.email_config_problems() == []
    assert any("EMAIL_TEST_RECIPIENTS" in p for p in settings.email_live_send_problems())
    ready = settings.model_copy(update={"email_test_recipients": " Me@Gmail.com , x@y.org "})
    assert ready.email_live_send_problems() == []
    assert ready.email_test_recipient_list == ["me@gmail.com", "x@y.org"]
    production = settings.model_copy(update={"app_env": "production"})
    assert production.email_test_only  # EMAIL_RECIPIENTS=test by default
    assert any("EMAIL_TEST_RECIPIENTS" in p for p in production.email_live_send_problems())
    everyone = production.model_copy(update={"email_recipients": "all"})
    assert not everyone.email_test_only and everyone.email_live_send_problems() == []
    still_test = settings.model_copy(update={"email_recipients": "all"})
    assert still_test.email_test_only  # outside production always test recipients
