"""Small synchronous client for Meta's official WhatsApp Cloud API.

The client makes a single request per call. It deliberately does not retry POST requests:
timeouts can be ambiguous, and blindly retrying could send a duplicate message. Delivery
queueing and retry decisions belong to a later integration stage.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

import httpx

from app.core.config import Settings
from app.integrations.whatsapp.errors import WhatsAppError
from app.integrations.whatsapp.types import SendResult

_RECIPIENT = re.compile(r"^\+?[1-9][0-9]{7,14}$")
_GRAPH_API = "https://graph.facebook.com"


class CloudApiClient:
    """Send text and approved template messages via the official Meta Cloud API.

    Outbound calls require both WHATSAPP_ENABLED and WHATSAPP_LIVE_SEND_ENABLED. Outside
    production they reach only the numbers in WHATSAPP_TEST_NUMBERS. Inject an
    ``httpx.BaseTransport`` in tests so calls are intercepted and never reach Meta.
    """

    def __init__(
        self,
        settings: Settings,
        *,
        transport: httpx.BaseTransport | None = None,
        client: httpx.Client | None = None,
    ) -> None:
        self.settings = settings
        self._owns_client = client is None
        self._client = client or httpx.Client(
            transport=transport,
            timeout=settings.whatsapp_timeout_seconds,
        )

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def __enter__(self) -> CloudApiClient:
        return self

    def __exit__(self, exc_type, exc, traceback) -> None:
        self.close()

    def send_text(self, recipient: str, text: str) -> SendResult:
        """Send a free-form text message (the caller must enforce the service window)."""
        body = text.strip()
        if not body:
            raise WhatsAppError("bad_request", "WhatsApp message text cannot be empty")
        if len(body) > 4096:
            raise WhatsAppError("bad_request", "WhatsApp message text exceeds 4096 characters")
        return self._send(recipient, {"type": "text", "text": {"body": body}})

    def send_interactive(self, recipient: str, interactive: Mapping[str, Any]) -> SendResult:
        """Send reply buttons or a list (built by integrations/whatsapp/interactive.py)."""
        if interactive.get("type") not in ("button", "list"):
            raise WhatsAppError("bad_request", "Interactive message must be buttons or a list")
        return self._send(recipient, {"type": "interactive", "interactive": dict(interactive)})

    def send_template(
        self,
        recipient: str,
        template_name: str,
        language: str,
        *,
        components: Sequence[Mapping[str, Any]] = (),
    ) -> SendResult:
        """Send a template by its Meta-approved name and locale."""
        name = template_name.strip()
        locale = language.strip()
        if not name or not locale:
            raise WhatsAppError("bad_request", "Template name and language are required")
        template: dict[str, Any] = {"name": name, "language": {"code": locale}}
        if components:
            template["components"] = [dict(component) for component in components]
        return self._send(recipient, {"type": "template", "template": template})

    def _send(self, recipient: str, message: dict[str, Any]) -> SendResult:
        self._require_live_send()
        number = recipient.strip()
        if not _RECIPIENT.fullmatch(number):
            raise WhatsAppError("bad_request", "Recipient must be an international phone number")
        normalized_number = number.lstrip("+")
        self._require_allowed_recipient(normalized_number)
        token = self.settings.whatsapp_access_token.get_secret_value()
        version = self.settings.whatsapp_graph_api_version
        phone_number_id = self.settings.whatsapp_phone_number_id.strip()
        url = f"{_GRAPH_API}/{version}/{phone_number_id}/messages"
        headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
        payload = {"messaging_product": "whatsapp", "to": normalized_number, **message}

        try:
            response = self._client.post(url, headers=headers, json=payload)
        except httpx.TimeoutException as exc:
            raise WhatsAppError(
                "timeout",
                "WhatsApp Cloud API request timed out; delivery is unknown",
                retryable=True,
            ) from exc
        except httpx.RequestError as exc:
            raise WhatsAppError(
                "unavailable", "WhatsApp Cloud API could not be reached", retryable=True
            ) from exc

        try:
            result = response.json()
        except ValueError:
            result = None
        if response.is_error:
            error_value = result.get("error") if isinstance(result, Mapping) else None
            provider_code = (
                str(error_value.get("code"))
                if isinstance(error_value, Mapping) and error_value.get("code") is not None
                else None
            )
            retryable = response.status_code == 429 or response.status_code >= 500
            raise WhatsAppError(
                "provider_error",
                f"WhatsApp Cloud API returned HTTP {response.status_code}",
                status=response.status_code,
                provider_code=provider_code,
                retryable=retryable,
            )

        provider_messages = result.get("messages") if isinstance(result, Mapping) else None
        provider_message_id = None
        if isinstance(provider_messages, list) and provider_messages:
            first = provider_messages[0]
            if isinstance(first, Mapping):
                provider_message_id = first.get("id")
        if not isinstance(provider_message_id, str) or not provider_message_id:
            raise WhatsAppError(
                "invalid_response", "WhatsApp Cloud API response did not contain a message id"
            )
        return SendResult(provider_message_id=provider_message_id, recipient=normalized_number)

    def _require_live_send(self) -> None:
        if not self.settings.whatsapp_enabled:
            raise WhatsAppError("disabled", "WhatsApp integration is disabled")
        if not self.settings.whatsapp_live_send_enabled:
            raise WhatsAppError("disabled", "Live WhatsApp sending is disabled")
        problems = self.settings.whatsapp_config_problems()
        if problems:
            raise WhatsAppError("config", "WhatsApp configuration is incomplete")

    def _require_allowed_recipient(self, digits: str) -> None:
        """Only WHATSAPP_TEST_NUMBERS can receive a live message outside production, and in
        production while WHATSAPP_RECIPIENTS=test."""
        if not self.settings.whatsapp_test_only:
            return
        if "+" + digits not in self.settings.whatsapp_test_number_list:
            raise WhatsAppError(
                "not_allowed",
                "Live WhatsApp messages go only to WHATSAPP_TEST_NUMBERS (outside production, "
                "or while WHATSAPP_RECIPIENTS=test)",
            )
