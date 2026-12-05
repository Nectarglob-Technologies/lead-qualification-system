"""The ID of the request being handled right now.

Set by the request middleware for every HTTP request, read by logging (so every log line of
a request carries its ID) and by error responses (so a user can quote it to support).
Works per request even when many requests run at the same time (contextvars).
"""

from __future__ import annotations

import re
import uuid
from contextvars import ContextVar, Token

REQUEST_ID_HEADER = "X-Request-ID"

_request_id: ContextVar[str | None] = ContextVar("request_id", default=None)

# Incoming IDs (e.g. from a webhook provider) are reused only if they look safe for logs
_SAFE_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


def new_request_id() -> str:
    return uuid.uuid4().hex


def sanitize_request_id(value: str | None) -> str | None:
    """Return the incoming ID if it is short and plain; otherwise None (a new one is made)."""
    if value and _SAFE_ID.match(value):
        return value
    return None


def get_request_id() -> str | None:
    return _request_id.get()


def set_request_id(value: str) -> Token:
    return _request_id.set(value)


def reset_request_id(token: Token) -> None:
    _request_id.reset(token)
