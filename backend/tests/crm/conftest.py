import pytest
from tests.crm.fake_dataverse import BASE, FakeDataverse, StaticTokens


def make_settings(**overrides):
    from app.core.config import Settings

    values = {
        "app_env": "test",
        "crm_provider": "dataverse",
        "dataverse_url": BASE,
        "dataverse_tenant_id": "11111111-2222-3333-4444-555555555555",
        "dataverse_client_id": "66666666-7777-8888-9999-000000000000",
        "dataverse_client_secret": "super-secret-value-123",
        "dataverse_test_data_allowed": True,
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


@pytest.fixture
def settings():
    return make_settings()


@pytest.fixture
def server():
    return FakeDataverse()


@pytest.fixture
def client(server, settings):
    from app.integrations.crm.dataverse import build_client

    return build_client(settings, transport=server, tokens=StaticTokens(), sleep=lambda s: None)


@pytest.fixture
def ready(server, client, settings):
    """A sandbox with the tables created (by the real setup code)."""
    from app.integrations.crm.dataverse import setup

    setup.apply(
        client, setup.plan(client, "yp", settings.dataverse_solution), progress=lambda m: None
    )
    return server


@pytest.fixture
def seeded(ready, client):
    from app.integrations.crm.dataverse import seed

    seed.apply_seed(client, "yp", seed.plan_seed("yp"), progress=lambda m: None)
    return ready
