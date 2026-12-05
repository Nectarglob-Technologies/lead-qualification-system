"""Mask personal data (emails, phone numbers) and secrets in text that may reach logs.

Prompts and model replies are never logged. This is for error messages and similar text,
which can sometimes echo part of a request.
"""

from __future__ import annotations

import re

from app.core.logging import redact_text

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+")
# 10+ digits, optionally with +, spaces, dashes or brackets (Indian and international numbers)
_PHONE = re.compile(r"(?<![\w])\+?\d[\d\s\-()]{8,}\d(?![\w])")
MAX_LENGTH = 300


def redact_pii(text: str, max_length: int = MAX_LENGTH) -> str:
    """Mask emails, phone numbers and secrets; shorten long text."""
    masked = _EMAIL.sub("[email]", text)
    masked = _PHONE.sub(
        lambda m: "[phone]" if sum(ch.isdigit() for ch in m.group(0)) >= 10 else m.group(0),
        masked,
    )
    masked = redact_text(masked)
    if len(masked) > max_length:
        masked = masked[: max_length - 3] + "..."
    return masked
