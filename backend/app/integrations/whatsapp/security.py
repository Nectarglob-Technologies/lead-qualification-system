"""Meta webhook verification helpers."""

from __future__ import annotations

import hashlib
import hmac
import re

from pydantic import SecretStr

type SecretValue = str | SecretStr
_SIGNATURE = re.compile(r"^sha256=([0-9a-fA-F]{64})$")


def _value(secret: SecretValue | None) -> str:
    if isinstance(secret, SecretStr):
        return secret.get_secret_value()
    return secret or ""


def verify_webhook_signature(
    raw_body: bytes, signature_header: str | None, app_secret: SecretValue | None
) -> bool:
    """Verify X-Hub-Signature-256 against the exact raw request bytes.

    Returns false for missing/malformed signatures or an empty app secret. It does not parse
    JSON and should be called before any webhook payload processing.
    """
    secret = _value(app_secret)
    match = _SIGNATURE.fullmatch(signature_header or "")
    if not secret or match is None:
        return False
    expected = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, match.group(1).lower())


def verify_webhook_token(received: str | None, expected: SecretValue | None) -> bool:
    """Compare Meta's GET verification token without timing-sensitive string comparison."""
    expected_value = _value(expected)
    if not received or not expected_value:
        return False
    return hmac.compare_digest(received.encode("utf-8"), expected_value.encode("utf-8"))
