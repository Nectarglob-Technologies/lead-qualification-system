"""WhatsApp settings fail closed and never expose secret values."""

from app.core.config import Settings


def test_whatsapp_defaults_are_disabled(monkeypatch):
    for name in (
        "WHATSAPP_ENABLED",
        "WHATSAPP_LIVE_SEND_ENABLED",
        "WHATSAPP_ACCESS_TOKEN",
        "WHATSAPP_APP_SECRET",
        "WHATSAPP_VERIFY_TOKEN",
        "WHATSAPP_PHONE_NUMBER_ID",
        "WHATSAPP_BUSINESS_ACCOUNT_ID",
    ):
        monkeypatch.delenv(name, raising=False)

    settings = Settings(_env_file=None)

    assert settings.whatsapp_enabled is False
    assert settings.whatsapp_live_send_enabled is False
    assert settings.whatsapp_config_problems() == []


def test_enabled_whatsapp_reports_missing_settings_without_secret_values():
    settings = Settings(_env_file=None, whatsapp_enabled=True)

    assert settings.whatsapp_config_problems() == [
        "WHATSAPP_APP_SECRET is not set",
        "WHATSAPP_VERIFY_TOKEN is not set",
        "WHATSAPP_PHONE_NUMBER_ID is not set",
        "WHATSAPP_BUSINESS_ACCOUNT_ID is not set",
    ]


def test_live_sending_requires_enabled_integration_and_access_token():
    settings = Settings(_env_file=None, whatsapp_live_send_enabled=True)

    assert "WHATSAPP_ENABLED must be true when live sending is enabled" in (
        settings.whatsapp_config_problems()
    )
    assert "WHATSAPP_ACCESS_TOKEN is not set" in settings.whatsapp_config_problems()


def test_secret_values_are_masked():
    settings = Settings(
        _env_file=None,
        whatsapp_access_token="token-value-for-test",
        whatsapp_app_secret="app-secret-for-test",
        whatsapp_verify_token="verify-token-for-test",
    )

    representation = repr(settings) + str(settings.model_dump())
    assert "token-value-for-test" not in representation
    assert "app-secret-for-test" not in representation
    assert "verify-token-for-test" not in representation


def test_test_numbers_and_live_send_problems():
    settings = Settings(
        _env_file=None,
        app_env="development",
        whatsapp_enabled=True,
        whatsapp_live_send_enabled=True,
        whatsapp_access_token="t",
        whatsapp_app_secret="s",
        whatsapp_verify_token="v",
        whatsapp_phone_number_id="1",
        whatsapp_business_account_id="2",
        whatsapp_test_numbers=" +91 98765 43210 , 919812345678,, ",
    )
    assert settings.whatsapp_test_number_list == ["+919876543210", "+919812345678"]
    assert settings.whatsapp_config_problems() == []  # receiving webhooks is not affected
    assert settings.whatsapp_live_send_problems() == []
    no_numbers = settings.model_copy(update={"whatsapp_test_numbers": ""})
    assert any("WHATSAPP_TEST_NUMBERS" in p for p in no_numbers.whatsapp_live_send_problems())
    assert no_numbers.whatsapp_config_problems() == []
    production = no_numbers.model_copy(update={"app_env": "production"})
    assert production.whatsapp_test_only  # WHATSAPP_RECIPIENTS=test by default
    assert any("WHATSAPP_TEST_NUMBERS" in p for p in production.whatsapp_live_send_problems())
    everyone = production.model_copy(update={"whatsapp_recipients": "all"})
    assert not everyone.whatsapp_test_only and everyone.whatsapp_live_send_problems() == []
    still_test = no_numbers.model_copy(update={"whatsapp_recipients": "all"})
    assert still_test.whatsapp_test_only  # outside production always test numbers
    off = settings.model_copy(update={"whatsapp_live_send_enabled": False})
    assert "WHATSAPP_LIVE_SEND_ENABLED is false" in off.whatsapp_live_send_problems()


def test_queue_and_review_defaults():
    settings = Settings(_env_file=None)
    assert settings.whatsapp_max_queue_minutes == 10
    assert settings.whatsapp_sending_timeout_minutes == 10
    assert settings.whatsapp_review_days == 7
