"""Request middleware: request ID, access log, security headers, crash safety net.

Runs around every HTTP request:
1. Takes a safe X-Request-ID from the caller, or creates one, and makes it current.
2. Adds X-Request-ID and basic security headers to the response.
3. If anything crashes unexpectedly, logs the full error and returns the standard
   500 JSON error (no stack trace is ever sent to the caller).
4. Writes one access-log line: method, path, status, duration, request ID.

Written as plain ASGI (not BaseHTTPMiddleware) so it works for every response type.
"""

from __future__ import annotations

import logging
import time

from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.errors import error_response
from app.core.request_context import (
    REQUEST_ID_HEADER,
    new_request_id,
    reset_request_id,
    sanitize_request_id,
    set_request_id,
)

access_logger = logging.getLogger("app.access")
error_logger = logging.getLogger("app.errors")

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",  # browsers must not guess content types
    "X-Frame-Options": "DENY",  # pages cannot be embedded in other sites' frames
    "Referrer-Policy": "no-referrer",  # do not leak URLs to other sites
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}


class RequestContextMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        incoming = Headers(scope=scope).get(REQUEST_ID_HEADER)
        request_id = sanitize_request_id(incoming) or new_request_id()
        token = set_request_id(request_id)
        started = time.perf_counter()
        state = {"status": 500, "response_started": False}

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                state["status"] = message["status"]
                state["response_started"] = True
                headers = MutableHeaders(scope=message)
                headers[REQUEST_ID_HEADER] = request_id
                for name, value in SECURITY_HEADERS.items():
                    if name not in headers:
                        headers[name] = value
            await send(message)

        try:
            await self.app(scope, receive, send_with_headers)
        except Exception:
            error_logger.exception(
                "Unhandled error on %s %s",
                scope.get("method"),
                scope.get("path"),
                extra={"request_id": request_id},
            )
            if state["response_started"]:
                raise  # too late to send a clean error; the server closes the connection
            response = error_response(
                500,
                "internal_error",
                "Something went wrong on our side. Please quote the request ID to support.",
            )
            await response(scope, receive, send_with_headers)
        finally:
            duration_ms = round((time.perf_counter() - started) * 1000, 1)
            access_logger.info(
                "%s %s %s %.1fms",
                scope.get("method"),
                scope.get("path"),
                state["status"],
                duration_ms,
                extra={
                    "request_id": request_id,
                    "method": scope.get("method"),
                    "path": scope.get("path"),
                    "status": state["status"],
                    "duration_ms": duration_ms,
                },
            )
            reset_request_id(token)
