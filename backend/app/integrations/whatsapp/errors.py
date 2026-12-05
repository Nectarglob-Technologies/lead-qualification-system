"""Safe, structured errors for the WhatsApp integration."""

from __future__ import annotations

# Raised before any network call: the message certainly was not sent.
NOT_SENT_KINDS = frozenset({"disabled", "config", "bad_request", "not_allowed"})


class WhatsAppError(Exception):
    """An API/configuration error whose message never includes credentials or raw payloads."""

    def __init__(
        self,
        kind: str,
        message: str,
        *,
        status: int | None = None,
        provider_code: str | None = None,
        retryable: bool = False,
    ) -> None:
        super().__init__(message)
        self.kind = kind
        self.message = message
        self.status = status
        self.provider_code = provider_code
        self.retryable = retryable

    def __str__(self) -> str:
        return self.message

    @property
    def not_sent(self) -> bool:
        """True when the message certainly did not reach Meta, or Meta refused it.

        Refused before any network call (disabled, config, bad_request, not_allowed), or an
        HTTP 4xx answer (Meta rejected the request). A timeout, a lost connection, a 5xx or an
        unreadable answer is unknown: the message may have been accepted.
        """
        if self.kind in NOT_SENT_KINDS:
            return True
        return self.status is not None and 400 <= self.status < 500


class WhatsAppPayloadError(ValueError):
    """A webhook payload is malformed or not a WhatsApp Business Account event."""
