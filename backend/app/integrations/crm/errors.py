"""One set of errors for every CRM connector.

    try:
        connector.check()
    except CrmError as exc:
        exc.kind        # e.g. "auth", "permission", "rate_limited"
        exc.retryable   # True for temporary problems

Messages explain what to do; they never contain the client secret or a token.
"""

from __future__ import annotations

from typing import Literal

CrmErrorKind = Literal[
    "config",  # settings missing or not allowed, package not installed
    "auth",  # login failed (wrong tenant / client id / secret, app user missing)
    "permission",  # logged in, but the security role does not allow this
    "not_found",  # table, column or record does not exist
    "bad_request",  # the CRM refused the request (400)
    "conflict",  # the record changed since we read it (412)
    "rate_limited",  # 429: too many requests, wait `retry_after` seconds
    "unavailable",  # network problem, timeout or CRM server error (5xx)
    "write_back_disabled",  # write-back is not available / switched off
    "unsafe",  # a sandbox script refused to run (test data not allowed, wrong solution)
]

RETRYABLE: frozenset[str] = frozenset({"rate_limited", "unavailable"})


class CrmError(Exception):
    def __init__(
        self,
        kind: CrmErrorKind,
        message: str,
        *,
        status: int | None = None,
        retry_after: float | None = None,
        crm_code: str | None = None,
    ) -> None:
        self.kind = kind
        self.message = message
        self.status = status
        self.retry_after = retry_after
        self.crm_code = crm_code
        super().__init__(message)

    @property
    def retryable(self) -> bool:
        return self.kind in RETRYABLE

    def __str__(self) -> str:
        return f"{self.kind}: {self.message}"


class WriteBackDisabledError(CrmError):
    def __init__(self, message: str | None = None) -> None:
        super().__init__(
            "write_back_disabled",
            message or "CRM write-back is not available yet (step C3); nothing was sent.",
        )
