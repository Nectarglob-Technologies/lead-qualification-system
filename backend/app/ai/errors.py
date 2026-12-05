"""One error type for everything that can go wrong in an AI call.

    try:
        result = gateway.generate(...)
    except AIError as exc:
        exc.kind        # e.g. "rate_limited", "timeout", "auth"
        exc.retryable   # True for temporary problems

AIError is an AppError, so if it reaches an endpoint the caller gets the standard error format
with a safe message (provider details are logged, with personal data masked, never returned).
"""

from __future__ import annotations

from typing import Literal

from app.ai.privacy import redact_pii
from app.core.errors import AppError

AIErrorKind = Literal[
    "config",  # settings missing / package not installed
    "auth",  # wrong key or no permission (401/403)
    "not_found",  # deployment name does not exist (404)
    "bad_request",  # request rejected by the provider (400/413/422)
    "rate_limited",  # 429
    "timeout",
    "unavailable",  # connection problem or provider error (5xx, 529)
    "invalid_output",  # model reply did not match the expected structure
    "budget_exceeded",  # daily spending cap reached
]

RETRYABLE: set[str] = {"rate_limited", "timeout", "unavailable"}

# HTTP status and safe message returned to API callers, per kind
_HTTP: dict[str, tuple[int, str]] = {
    "config": (503, "The AI service is not configured."),
    "auth": (502, "The AI service rejected our credentials."),
    "not_found": (502, "The configured AI model deployment was not found."),
    "bad_request": (502, "The AI service rejected the request."),
    "rate_limited": (503, "The AI service is busy. Please try again shortly."),
    "timeout": (504, "The AI service did not answer in time."),
    "unavailable": (503, "The AI service is not available. Please try again shortly."),
    "invalid_output": (502, "The AI answer could not be understood."),
    "budget_exceeded": (429, "Today's AI spending limit has been reached."),
}


class AIError(AppError):
    def __init__(
        self,
        kind: AIErrorKind,
        detail: str = "",
        *,
        status: int | None = None,
        retry_after: float | None = None,
    ) -> None:
        self.kind = kind
        self.detail = redact_pii(detail) if detail else ""  # for logs only
        self.provider_status = status
        self.retry_after = retry_after
        self.status_code, message = _HTTP.get(kind, (502, "The AI service failed."))
        self.code = f"ai_{kind}"
        headers = None
        if retry_after is not None and kind in ("rate_limited", "budget_exceeded"):
            headers = {"Retry-After": str(max(1, int(retry_after)))}
        super().__init__(message, headers=headers)

    @property
    def retryable(self) -> bool:
        return self.kind in RETRYABLE

    def __str__(self) -> str:
        return f"{self.kind}: {self.detail}" if self.detail else self.kind


def _retry_after_from(exc: BaseException) -> float | None:
    response = getattr(exc, "response", None)
    headers = getattr(response, "headers", None)
    if not headers:
        return None
    for name in ("retry-after-ms", "retry-after"):
        try:
            value = headers.get(name)
        except Exception:  # noqa: BLE001
            return None
        if value:
            try:
                seconds = float(value)
            except (TypeError, ValueError):
                continue
            return seconds / 1000 if name == "retry-after-ms" else seconds
    return None


def classify_exception(exc: BaseException) -> AIError:
    """Turn any exception from the openai / anthropic libraries into an AIError.

    Works by class name and status code, so it covers both libraries (they share names such
    as APITimeoutError, APIConnectionError, APIStatusError) without importing them.
    """
    if isinstance(exc, AIError):
        return exc
    names = {cls.__name__ for cls in type(exc).__mro__}
    detail = f"{type(exc).__name__}: {exc}"

    if names & {"APITimeoutError", "TimeoutException", "TimeoutError", "ReadTimeout"}:
        return AIError("timeout", detail)
    if names & {"APIConnectionError", "ConnectError", "ConnectionError"}:
        return AIError("unavailable", detail)

    status = getattr(exc, "status_code", None)
    if isinstance(status, int):
        retry_after = _retry_after_from(exc)
        if status in (401, 403):
            kind: AIErrorKind = "auth"
        elif status == 404:
            kind = "not_found"
        elif status == 408:
            kind = "timeout"
        elif status == 429:
            kind = "rate_limited"
        elif status >= 500:  # includes Anthropic's 529 "overloaded"
            kind = "unavailable"
        else:
            kind = "bad_request"
        return AIError(kind, detail, status=status, retry_after=retry_after)

    return AIError("unavailable", detail)
