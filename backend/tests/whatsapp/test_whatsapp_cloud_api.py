import json

import httpx
import pytest

from app.core.config import Settings
from app.integrations.whatsapp.cloud_api import CloudApiClient
from app.integrations.whatsapp.errors import WhatsAppError


def live_settings(**overrides):
    values = {
        "app_env": "production",  # calls are intercepted by MockTransport; never reach Meta
        "whatsapp_recipients": "all",
        "whatsapp_enabled": True,
        "whatsapp_live_send_enabled": True,
        "whatsapp_access_token": "test-token-not-real",
        "whatsapp_app_secret": "test-app-secret",
        "whatsapp_verify_token": "test-verify-token",
        "whatsapp_phone_number_id": "123456789",
        "whatsapp_business_account_id": "987654321",
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


def test_cloud_client_sends_through_injected_httpx_transport_only():
    captured = []

    def handle(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(200, json={"messages": [{"id": "wamid.mock-1"}]})

    transport = httpx.MockTransport(handle)
    with CloudApiClient(live_settings(), transport=transport) as client:
        result = client.send_text("+919876543210", "Hello")

    request = captured[0]
    assert str(request.url) == "https://graph.facebook.com/v27.0/123456789/messages"
    assert request.headers["Authorization"] == "Bearer test-token-not-real"
    assert json.loads(request.content) == {
        "messaging_product": "whatsapp",
        "to": "919876543210",
        "type": "text",
        "text": {"body": "Hello"},
    }
    assert result.provider_message_id == "wamid.mock-1"


def test_cloud_client_template_payload_is_mocked():
    captured = []

    def handle(request: httpx.Request) -> httpx.Response:
        captured.append(json.loads(request.content))
        return httpx.Response(200, json={"messages": [{"id": "wamid.mock-template"}]})

    with CloudApiClient(live_settings(), transport=httpx.MockTransport(handle)) as client:
        result = client.send_template(
            "919876543210",
            "welcome_student",
            "en_US",
            components=[{"type": "body", "parameters": [{"type": "text", "text": "Priya"}]}],
        )

    assert result.provider_message_id == "wamid.mock-template"
    assert captured[0]["type"] == "template"
    assert captured[0]["template"]["name"] == "welcome_student"
    assert captured[0]["template"]["language"] == {"code": "en_US"}


def test_disabled_client_refuses_before_http_transport_is_called():
    requests = []
    transport = httpx.MockTransport(lambda request: requests.append(request))
    settings = Settings(_env_file=None)

    with (
        CloudApiClient(settings, transport=transport) as client,
        pytest.raises(WhatsAppError, match="integration is disabled"),
    ):
        client.send_text("919876543210", "No network")

    assert requests == []


def test_live_send_switch_alone_still_refuses_before_http_transport_is_called():
    requests = []
    transport = httpx.MockTransport(lambda request: requests.append(request))
    settings = Settings(_env_file=None, whatsapp_live_send_enabled=True)

    with (
        CloudApiClient(settings, transport=transport) as client,
        pytest.raises(WhatsAppError, match="integration is disabled"),
    ):
        client.send_text("919876543210", "No network")

    assert requests == []


@pytest.mark.parametrize("app_env", ["development", "test"])
def test_outside_production_only_test_numbers_receive_live_messages(app_env):
    requests = []

    def handle(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"messages": [{"id": "wamid.test"}]})

    transport = httpx.MockTransport(handle)
    settings = live_settings(app_env=app_env, whatsapp_test_numbers="+91 98765-43210")
    with CloudApiClient(settings, transport=transport) as client:
        with pytest.raises(WhatsAppError, match="WHATSAPP_TEST_NUMBERS") as refused:
            client.send_text("919812345678", "Not a test number")
        assert refused.value.kind == "not_allowed" and refused.value.not_sent
        assert requests == []
        result = client.send_text("+919876543210", "A test number")
    assert result.provider_message_id == "wamid.test"
    assert len(requests) == 1


def test_production_sends_only_to_test_numbers_while_recipients_is_test():
    requests = []

    def handle(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"messages": [{"id": "wamid.test"}]})

    settings = live_settings(whatsapp_recipients="test", whatsapp_test_numbers="+919876543210")
    with CloudApiClient(settings, transport=httpx.MockTransport(handle)) as client:
        with pytest.raises(WhatsAppError, match="WHATSAPP_TEST_NUMBERS") as refused:
            client.send_text("919812345678", "A student")
        assert refused.value.kind == "not_allowed" and requests == []
        result = client.send_text("+919876543210", "A test number")
    assert result.provider_message_id == "wamid.test"


@pytest.mark.parametrize("app_env", ["development", "test"])
def test_no_test_numbers_means_nothing_is_sent_outside_production(app_env):
    requests = []
    transport = httpx.MockTransport(lambda request: requests.append(request))
    settings = live_settings(app_env=app_env)
    with (
        CloudApiClient(settings, transport=transport) as client,
        pytest.raises(WhatsAppError, match="WHATSAPP_TEST_NUMBERS"),
    ):
        client.send_text("919876543210", "No network")
    assert requests == []


def test_interactive_buttons_payload():
    captured = []

    def handle(request: httpx.Request) -> httpx.Response:
        captured.append(json.loads(request.content))
        return httpx.Response(200, json={"messages": [{"id": "wamid.buttons"}]})

    interactive = {
        "type": "button",
        "body": {"text": "Which course?"},
        "action": {"buttons": [{"type": "reply", "reply": {"id": "MBA", "title": "MBA"}}]},
    }
    with CloudApiClient(live_settings(), transport=httpx.MockTransport(handle)) as client:
        client.send_interactive("+919876543210", interactive)
        with pytest.raises(WhatsAppError, match="buttons or a list"):
            client.send_interactive("+919876543210", {"type": "product"})
    assert captured[0]["type"] == "interactive"
    assert captured[0]["interactive"]["action"]["buttons"][0]["reply"]["id"] == "MBA"
    assert len(captured) == 1


@pytest.mark.parametrize(
    ("status", "kind", "not_sent"),
    [(429, "provider_error", True), (400, "provider_error", True), (500, "provider_error", False),
     (None, "timeout", False), (None, "unavailable", False), (None, "disabled", True)],
)  # fmt: skip
def test_not_sent_is_true_only_when_meta_certainly_did_not_accept(status, kind, not_sent):
    assert WhatsAppError(kind, "x", status=status).not_sent is not_sent


def test_cloud_error_does_not_expose_response_body_or_access_token():
    transport = httpx.MockTransport(
        lambda request: httpx.Response(
            401,
            json={"error": {"code": 190, "message": "test-token-not-real was rejected"}},
        )
    )
    with (
        CloudApiClient(live_settings(), transport=transport) as client,
        pytest.raises(WhatsAppError) as caught,
    ):
        client.send_text("919876543210", "Hello")

    assert caught.value.provider_code == "190"
    assert "test-token-not-real" not in str(caught.value)
    assert "rejected" not in str(caught.value)
