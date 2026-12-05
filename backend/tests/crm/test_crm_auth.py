"""Login with msal (client credentials): caching, refresh, readable errors."""

import sys
import types

import pytest

from app.integrations.crm.dataverse.auth import MsalTokenProvider
from app.integrations.crm.errors import CrmError


class FakeApp:
    created = []

    def __init__(self, client_id, authority, client_credential):
        self.answers = FakeApp.next_answers
        FakeApp.created.append((client_id, authority))
        self.scopes = []

    def acquire_token_for_client(self, scopes):
        self.scopes.append(scopes)
        return self.answers.pop(0)


@pytest.fixture
def msal(monkeypatch):
    FakeApp.created = []
    module = types.SimpleNamespace(ConfidentialClientApplication=FakeApp)
    monkeypatch.setitem(sys.modules, "msal", module)
    return FakeApp


def provider():
    return MsalTokenProvider(
        tenant_id="t1",
        client_id="c1",
        client_secret="s3cr3t",
        resource="https://org.crm8.dynamics.com",
    )


def test_token_is_cached(msal):
    msal.next_answers = [{"access_token": "A", "expires_in": 3600}]
    tokens = provider()
    assert tokens.get_token() == "A" and tokens.get_token() == "A"
    assert msal.created == [("c1", "https://login.microsoftonline.com/t1")]


def test_force_refresh_asks_again(msal):
    msal.next_answers = [{"access_token": "A", "expires_in": 3600}]
    tokens = provider()
    tokens.get_token()
    msal.next_answers = [{"access_token": "B", "expires_in": 3600}]
    assert tokens.get_token(force_refresh=True) == "B"
    assert len(msal.created) == 2


def test_scope_is_the_environment(msal):
    msal.next_answers = [{"access_token": "A", "expires_in": 3600}]
    tokens = provider()
    tokens.get_token()
    assert tokens._app.scopes == [["https://org.crm8.dynamics.com/.default"]]


@pytest.mark.parametrize(
    ("code", "words"),
    [
        ("AADSTS7000215", "secret is wrong"),
        ("AADSTS7000222", "expired"),
        ("AADSTS700016", "DATAVERSE_CLIENT_ID"),
        ("AADSTS90002", "DATAVERSE_TENANT_ID"),
    ],
)
def test_login_errors_are_explained(msal, code, words):
    msal.next_answers = [
        {"error": "invalid_client", "error_description": f"{code}: details\nTrace"}
    ]
    with pytest.raises(CrmError) as err:
        provider().get_token()
    assert err.value.kind == "auth" and words in err.value.message and code in err.value.message
    assert "s3cr3t" not in err.value.message


def test_msal_missing(monkeypatch):
    monkeypatch.setitem(sys.modules, "msal", None)
    with pytest.raises(CrmError) as err:
        provider().get_token()
    assert err.value.kind == "config" and "setup.ps1" in err.value.message


def test_network_problem_in_login(monkeypatch, msal):
    class Broken(FakeApp):
        def acquire_token_for_client(self, scopes):
            raise OSError("no network")

    monkeypatch.setattr(sys.modules["msal"], "ConfidentialClientApplication", Broken)
    msal.next_answers = []
    with pytest.raises(CrmError) as err:
        provider().get_token()
    assert err.value.kind == "unavailable"
