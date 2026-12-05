"""CRM settings (C1): safe defaults, clear problems, no secrets shown."""

import pytest
from tests.crm.conftest import make_settings


def test_defaults_are_off():
    from app.core.config import Settings

    settings = Settings(_env_file=None)
    assert settings.crm_provider == "none"
    assert settings.crm_write_back_enabled is False
    assert settings.dataverse_test_data_allowed is False
    assert settings.crm_config_problems() == []


def test_no_crm_means_no_connector():
    from app.integrations.crm import build_connector

    assert build_connector(make_settings(crm_provider="none")) is None


def test_write_back_cannot_be_switched_on_yet():
    from app.integrations.crm import CrmError, build_connector

    settings = make_settings(crm_write_back_enabled=True)
    assert any("CRM_WRITE_BACK_ENABLED" in p for p in settings.crm_config_problems())
    with pytest.raises(CrmError) as error:
        build_connector(settings)
    assert error.value.kind == "config"


def test_missing_dataverse_settings_are_listed():
    problems = make_settings(
        dataverse_url="", dataverse_tenant_id="", dataverse_client_id="", dataverse_client_secret=""
    ).crm_config_problems()
    assert problems == [
        "DATAVERSE_URL is not set",
        "DATAVERSE_TENANT_ID is not set",
        "DATAVERSE_CLIENT_ID is not set",
        "DATAVERSE_CLIENT_SECRET is not set",
    ]


@pytest.mark.parametrize(
    ("given", "kept"),
    [
        ("https://org1.crm8.dynamics.com/", "https://org1.crm8.dynamics.com"),
        ("https://org1.crm8.dynamics.com/api/data/v9.2/", "https://org1.crm8.dynamics.com"),
        ("  https://org1.crm.dynamics.com  ", "https://org1.crm.dynamics.com"),
    ],
)
def test_environment_url_is_normalised(given, kept):
    settings = make_settings(dataverse_url=given)
    assert settings.dataverse_url == kept
    assert settings.crm_config_problems() == []


@pytest.mark.parametrize("url", ["http://org1.crm8.dynamics.com", "https://example.com"])
def test_wrong_environment_url(url):
    assert any(
        "DATAVERSE_URL must look like" in p
        for p in make_settings(dataverse_url=url).crm_config_problems()
    )


@pytest.mark.parametrize(
    ("prefix", "ok"),
    [
        ("yp", True),
        ("YP_", True),
        ("y", False),
        ("1abc", False),
        ("mscrm", False),
        ("abcdefghi", False),
    ],
)
def test_prefix_rules(prefix, ok):
    problems = make_settings(dataverse_prefix=prefix).crm_config_problems()
    assert (problems == []) is ok


def test_secret_is_never_shown():
    settings = make_settings()
    assert "super-secret-value-123" not in repr(settings)
    assert "super-secret-value-123" not in str(settings.model_dump())
