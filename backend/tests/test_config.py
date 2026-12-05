"""Settings load correctly and build safe connection details."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.core.config import Settings


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch):
    """Start each test without settings in the environment (CI sets APP_ENV, DB_*, JWT_*...),
    so the defaults are tested. A test may still set its own with monkeypatch.setenv."""
    for name in Settings.model_fields:
        monkeypatch.delenv(name.upper(), raising=False)


def make(**overrides) -> Settings:
    """Settings that ignore the real .env file, so tests are repeatable."""
    return Settings(_env_file=None, **overrides)


def test_defaults_point_to_local_services():
    s = make()
    assert s.db_host == "localhost"
    assert s.db_port == 5432
    assert s.db_name == "lead_qualification"
    assert s.db_user == "lq_app"
    assert s.redis_url == "redis://localhost:6379/0"
    assert s.app_env == "development"
    assert not s.is_production


def test_password_with_special_characters_is_url_encoded():
    s = make(db_password="Lq#2026@Yangpoo%!")
    assert s.database_url == (
        "postgresql+psycopg://lq_app:Lq%232026%40Yangpoo%25%21@localhost:5432/lead_qualification"
    )


def test_masked_url_never_contains_the_password():
    s = make(db_password="super-secret")
    assert "super-secret" not in s.database_url_masked
    assert "***" in s.database_url_masked
    assert "super-secret" not in repr(s)  # SecretStr hides it in logs/repr


def test_psycopg_kwargs_use_raw_password():
    s = make(db_password="p@ss#1")
    kwargs = s.psycopg_connect_kwargs
    assert kwargs["password"] == "p@ss#1"
    assert kwargs["dbname"] == "lead_qualification"


def test_log_level_is_case_insensitive():
    assert make(log_level="debug").log_level == "DEBUG"


def test_invalid_app_env_is_rejected():
    with pytest.raises(ValidationError):
        make(app_env="staging-ish")


def test_invalid_redis_url_is_rejected():
    with pytest.raises(ValidationError):
        make(redis_url="localhost:6379")


def test_environment_variables_override_defaults(monkeypatch):
    monkeypatch.setenv("DB_PORT", "5433")
    monkeypatch.setenv("APP_ENV", "test")
    s = make()
    assert s.db_port == 5433
    assert s.app_env == "test"


def test_admin_url_requires_admin_settings():
    with pytest.raises(ValueError, match="DB_ADMIN_USER"):
        _ = make().database_admin_url
    with pytest.raises(ValueError):
        _ = make(db_admin_user="postgres", db_admin_password="").database_admin_url


def test_admin_url_is_encoded_and_separate_from_app_url():
    s = make(db_password="app", db_admin_user="postgres", db_admin_password="Adm#1@x")
    assert s.database_admin_url == (
        "postgresql+psycopg://postgres:Adm%231%40x@localhost:5432/lead_qualification"
    )
    assert "postgres:" not in s.database_url  # the app never uses the admin login


def test_pool_settings_have_safe_defaults():
    s = make()
    assert (s.db_pool_size, s.db_max_overflow, s.db_echo) == (5, 10, False)


# ---------- Step 3 settings ----------
def test_api_defaults_are_local_and_safe():
    s = make()
    assert (s.api_host, s.api_port) == ("127.0.0.1", 8000)
    assert s.cors_origin_list == []
    assert (s.log_format, s.log_file) == ("console", None)
    assert (s.page_size_default, s.page_size_max) == (50, 100)


def test_docs_are_automatic_by_environment_unless_forced():
    assert make(app_env="development").docs_enabled is True
    assert make(app_env="test").docs_enabled is True
    assert make(app_env="production").docs_enabled is False
    assert make(app_env="production", api_docs_enabled=True).docs_enabled is True
    assert make(app_env="development", api_docs_enabled=False).docs_enabled is False


def test_cors_origins_are_split_and_trimmed():
    s = make(cors_origins=" http://localhost:5173/ , https://app.example.com ")
    assert s.cors_origin_list == ["http://localhost:5173", "https://app.example.com"]


def test_empty_log_file_means_console_only():
    assert make(log_file="  ").log_file is None
    assert make(log_format="JSON").log_format == "json"


def test_page_default_cannot_exceed_max():
    with pytest.raises(ValidationError):
        make(page_size_default=200, page_size_max=100)


# ---------- Step 4 settings ----------
def test_login_defaults():
    s = make()
    assert s.access_token_minutes == 60
    assert (s.login_max_attempts, s.login_lock_minutes, s.login_rate_limit_per_minute) == (
        5,
        15,
        10,
    )


def test_api_refuses_missing_or_short_secret():
    with pytest.raises(ValueError, match="JWT_SECRET_KEY is not set"):
        make().check_api_secrets()
    with pytest.raises(ValueError, match="too short"):
        make(jwt_secret_key="short").check_api_secrets()
    make(jwt_secret_key="x" * 32).check_api_secrets()  # long enough: no error


def test_secret_is_hidden():
    s = make(jwt_secret_key="very-secret-value-0123456789-abcdef")
    assert "very-secret-value" not in repr(s)
