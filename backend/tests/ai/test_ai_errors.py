"""Error classification and masking of personal data."""

from __future__ import annotations

import pytest
from tests.ai.helpers import APIConnectionError, APITimeoutError, FakeStatusError

from app.ai.errors import AIError, classify_exception
from app.ai.privacy import redact_pii


@pytest.mark.parametrize(
    ("status", "kind", "retryable"),
    [
        (400, "bad_request", False),
        (401, "auth", False),
        (403, "auth", False),
        (404, "not_found", False),
        (408, "timeout", True),
        (413, "bad_request", False),
        (422, "bad_request", False),
        (429, "rate_limited", True),
        (500, "unavailable", True),
        (503, "unavailable", True),
        (529, "unavailable", True),
    ],
)
def test_status_codes(status, kind, retryable):
    error = classify_exception(FakeStatusError(status))
    assert error.kind == kind
    assert error.retryable is retryable
    assert error.provider_status == status
    assert error.code == f"ai_{kind}"


def test_timeouts_and_connection_problems_by_class_name():
    assert classify_exception(APITimeoutError("slow")).kind == "timeout"
    assert classify_exception(APIConnectionError("refused")).kind == "unavailable"
    assert classify_exception(RuntimeError("??")).kind == "unavailable"


def test_retry_after_header_is_read():
    error = classify_exception(FakeStatusError(429, headers={"retry-after": "7"}))
    assert error.retry_after == 7
    assert error.headers == {"Retry-After": "7"}
    ms = classify_exception(FakeStatusError(429, headers={"retry-after-ms": "1500"}))
    assert ms.retry_after == 1.5


def test_ai_error_passes_through_unchanged():
    original = AIError("config", "AZURE_AI_ENDPOINT is not set")
    assert classify_exception(original) is original


def test_safe_message_for_callers_and_masked_detail_for_logs():
    error = classify_exception(
        FakeStatusError(400, "bad input from priya.k@example.com phone +91 98765 43210")
    )
    assert error.message == "The AI service rejected the request."
    assert error.status_code == 502
    assert "example.com" not in error.detail
    assert "98765" not in error.detail
    assert "[email]" in error.detail and "[phone]" in error.detail


def test_redact_pii():
    text = "Call 9876543210 or mail a.b@c.co.in, api_key=abc123, year 2026, id 12345"
    masked = redact_pii(text)
    assert "9876543210" not in masked
    assert "a.b@c.co.in" not in masked
    assert "abc123" not in masked
    assert "2026" in masked and "12345" in masked  # short numbers stay
    assert len(redact_pii("x" * 1000)) == 300
