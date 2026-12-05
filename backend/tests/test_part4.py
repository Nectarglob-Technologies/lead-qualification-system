"""Part 4 without a database: template placeholders, Graph sign-in modes, monitoring rules."""

from __future__ import annotations

import sys
import types
from datetime import UTC, datetime, timedelta

import pytest

from app.core.config import Settings
from app.services.campaign_rules import FILLABLE, placeholder_problems


# --- template placeholders ----------------------------------------------------------------
def test_seed_style_placeholders_are_reported():
    body = "Hi {{first_name}}, {{offer}} for the {{ intake }} batch closes on {{offer_deadline}}"
    assert placeholder_problems("whatsapp", None, body) == ["intake", "offer", "offer_deadline"]


def test_supported_placeholders_pass_and_other_channels_are_not_checked():
    assert placeholder_problems("whatsapp", None, "Hi {{first_name}}, about {{programme}}") == []
    email = "Hi {{first_name}}\n\n{{chat_link}}"
    assert placeholder_problems("email", "{{first_name}}, {{programme}}", email) == []
    assert placeholder_problems("email", "{{course}}", "x") == ["course"]
    assert placeholder_problems("sms", None, "{{anything}}") == []
    assert placeholder_problems("whatsapp", None, "Hi", variables=["intake"]) == ["intake"]


def test_fillable_matches_what_the_senders_fill():
    from app.integrations.email.render import VARIABLES

    assert set(FILLABLE["email"]) == set(VARIABLES)
    assert set(FILLABLE["whatsapp"]) == {"first_name", "programme"}


# --- Graph sign-in modes ------------------------------------------------------------------
def _settings(**values) -> Settings:
    base = {
        "app_env": "test",
        "email_enabled": True,
        "email_mailbox": "lqa@yangpoo.in",
        "email_link_secret": "x" * 40,
        "email_public_base_url": "https://lqa.example.in",
    }
    return Settings(_env_file=None, **{**base, **values})


def test_config_problems_follow_the_sign_in_mode():
    secret = _settings(graph_tenant_id="t", graph_client_id="c")
    assert "GRAPH_CLIENT_SECRET is not set" in secret.email_config_problems()
    cert = _settings(graph_auth_mode="certificate", graph_tenant_id="t", graph_client_id="c")
    assert any("GRAPH_CERTIFICATE_PATH" in p for p in cert.email_config_problems())
    assert not any("SECRET" in p for p in cert.email_config_problems())
    identity = _settings(graph_auth_mode="managed_identity")
    assert identity.email_config_problems() == []  # no tenant / client id / secret needed


@pytest.fixture
def fake_msal(monkeypatch):
    made = {}

    class Confidential:
        def __init__(self, client_id, authority, client_credential):
            made["confidential"] = (client_id, authority, client_credential)

        def acquire_token_for_client(self, scopes):
            return {"access_token": "tok", "expires_in": 3600}

    class ManagedClient:
        def __init__(self, identity, http_client):
            made["identity"] = identity

        def acquire_token_for_client(self, resource):
            made["resource"] = resource
            return {"access_token": "mi-tok", "expires_in": 3600}

    module = types.SimpleNamespace(
        ConfidentialClientApplication=Confidential,
        ManagedIdentityClient=ManagedClient,
        SystemAssignedManagedIdentity=lambda: "system",
        UserAssignedManagedIdentity=lambda client_id: f"user:{client_id}",
    )
    monkeypatch.setitem(sys.modules, "msal", module)
    monkeypatch.setitem(sys.modules, "requests", types.SimpleNamespace(Session=lambda: None))
    return made


def test_secret_and_managed_identity_providers(fake_msal):
    from app.integrations.email.auth import token_provider

    secret = _settings(graph_tenant_id="tenant", graph_client_id="client",
                       graph_client_secret="s3cret")  # fmt: skip
    assert token_provider(secret).get_token() == "tok"
    assert fake_msal["confidential"] == (
        "client", "https://login.microsoftonline.com/tenant", "s3cret"
    )  # fmt: skip
    system = token_provider(_settings(graph_auth_mode="managed_identity"))
    assert system.get_token() == "mi-tok"
    assert fake_msal["identity"] == "system"
    assert fake_msal["resource"] == "https://graph.microsoft.com"
    user = _settings(graph_auth_mode="managed_identity", graph_managed_identity_client_id="abc")
    token_provider(user).get_token()
    assert fake_msal["identity"] == "user:abc"


def test_certificate_provider_reads_a_pfx(tmp_path, fake_msal):
    pytest.importorskip("cryptography")
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.hazmat.primitives.serialization import pkcs12
    from cryptography.x509.oid import NameOID

    from app.integrations.email.auth import token_provider
    from app.integrations.email.errors import EmailError

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "lqa")])
    now = datetime.now(UTC)
    cert = (
        x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
        .serial_number(1).not_valid_before(now).not_valid_after(now + timedelta(days=30))
        .sign(key, hashes.SHA256())
    )  # fmt: skip
    pfx = tmp_path / "lqa.pfx"
    pfx.write_bytes(pkcs12.serialize_key_and_certificates(
        b"lqa", key, cert, None, serialization.BestAvailableEncryption(b"pw")))  # fmt: skip
    cert_mode = {"graph_auth_mode": "certificate", "graph_tenant_id": "t", "graph_client_id": "c"}
    settings = _settings(
        **cert_mode, graph_certificate_path=str(pfx), graph_certificate_password="pw"
    )
    token_provider(settings).get_token()
    credential = fake_msal["confidential"][2]
    assert credential["thumbprint"] == cert.fingerprint(hashes.SHA1()).hex()  # noqa: S303
    assert credential["private_key"].startswith("-----BEGIN PRIVATE KEY-----")
    wrong = _settings(**cert_mode, graph_certificate_path=str(pfx), graph_certificate_password="no")
    with pytest.raises(EmailError, match="could not be opened"):
        token_provider(wrong)
    missing = _settings(graph_auth_mode="certificate", graph_certificate_path=str(tmp_path / "x"))
    with pytest.raises(EmailError, match="not found"):
        token_provider(missing)


# --- monitoring ---------------------------------------------------------------------------
class FakeRedis:
    def __init__(self, hashes=None):
        self.hashes = hashes or {}
        self.keys = {}

    def hgetall(self, key):
        return self.hashes.get(key, {})

    def set(self, key, value, nx=False, ex=None):
        if nx and key in self.keys:
            return False
        self.keys[key] = value
        return True


def test_job_problems_never_ran_stale_and_failed():
    pytest.importorskip("sqlalchemy")
    from app.services.monitoring_service import job_problems

    now = datetime.now(UTC)
    fresh = (now - timedelta(seconds=20)).isoformat(timespec="seconds")
    old = (now - timedelta(hours=2)).isoformat(timespec="seconds")
    hashes = {
        "lqa:job:status:whatsapp_round": {"last_finished": fresh, "ok": "1", "runs": "5"},
        "lqa:job:status:email_round": {"last_finished": old, "ok": "1", "runs": "5"},
        "lqa:job:status:campaign_tick": {
            "last_finished": fresh,
            "ok": "0",
            "runs": "5",
            "error": "AppError: x",
        },  # fmt: skip
        "lqa:job:status:nightly_rescore": {"last_finished": old, "ok": "1", "runs": "1"},
    }
    keys = {p["key"] for p in job_problems(FakeRedis(hashes), now)}
    assert "job_stale:email_round" in keys
    assert "job_failed:campaign_tick" in keys
    assert "job_never:routing" in keys
    assert not any(k.endswith(":whatsapp_round") for k in keys)
    assert not any(k.endswith(":nightly_rescore") for k in keys)  # daily: 2 h is fine
    assert not any(k.endswith(":watchdog") for k in keys)
