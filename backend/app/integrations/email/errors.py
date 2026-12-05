"""Safe, structured errors for email (messages never include secrets or email bodies)."""

from __future__ import annotations

# Raised before any network call, or by the draft step: the email certainly was not sent.
NOT_SENT_KINDS = frozenset({"disabled", "config", "bad_request", "not_allowed", "draft_failed"})


class EmailError(Exception):
    def __init__(
        self,
        kind: str,
        message: str,
        *,
        status: int | None = None,
        retryable: bool = False,
    ) -> None:
        super().__init__(message)
        self.kind = kind
        self.message = message
        self.status = status
        self.retryable = retryable

    def __str__(self) -> str:
        return self.message

    @property
    def not_sent(self) -> bool:
        """True when the email certainly was not sent: refused before the call, failed while
        only creating the draft, or an HTTP 4xx answer to the send. A timeout, a lost
        connection or a 5xx on the send is unknown: Microsoft may have sent it."""
        if self.kind in NOT_SENT_KINDS:
            return True
        return self.status is not None and 400 <= self.status < 500
