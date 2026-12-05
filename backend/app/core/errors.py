"""Application errors and the handlers that turn every error into one JSON format.

Raise these from endpoints and services:

    raise NotFoundError("Programme 'XYZ' was not found.")

Every error response looks like:
    {"error": {"code": "...", "message": "...", "details": ..., "request_id": "..."}}
Internal details (SQL, stack traces) are logged on the server, never sent to the caller.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.schemas.common import error_payload
from app.core.request_context import REQUEST_ID_HEADER, get_request_id

logger = logging.getLogger("app.errors")


# ---------------------------------------------------------------------------
# Error types used by the application
# ---------------------------------------------------------------------------
class AppError(Exception):
    """Base class: an expected error with an HTTP status and a stable error code."""

    status_code = 400
    code = "bad_request"
    default_message = "The request could not be processed."

    headers: dict[str, str] | None = None

    def __init__(
        self,
        message: str | None = None,
        details: Any | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        self.message = message or self.default_message
        self.details = details
        if headers is not None:
            self.headers = headers
        super().__init__(self.message)


class BadRequestError(AppError):
    status_code, code, default_message = 400, "bad_request", "The request is not valid."


class UnauthorizedError(AppError):
    status_code, code, default_message = 401, "unauthorized", "Please log in."
    headers = {"WWW-Authenticate": "Bearer"}  # tells clients a login token is expected


class ForbiddenError(AppError):
    status_code, code, default_message = 403, "forbidden", "You are not allowed to do this."


class NotFoundError(AppError):
    status_code, code, default_message = 404, "not_found", "The requested item was not found."


class ConflictError(AppError):
    status_code, code, default_message = (
        409,
        "conflict",
        "This conflicts with existing data (for example, a duplicate).",
    )


class TooManyRequestsError(AppError):
    status_code, code, default_message = (
        429,
        "too_many_requests",
        "Too many attempts. Please wait a moment and try again.",
    )


class ServiceUnavailableError(AppError):
    status_code, code, default_message = (
        503,
        "service_unavailable",
        "A required service is not available. Please try again shortly.",
    )


# HTTP statuses raised by the framework itself (unknown URL, wrong method, ...)
_HTTP_CODES = {
    400: "bad_request",
    401: "unauthorized",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    409: "conflict",
    413: "payload_too_large",
    415: "unsupported_media_type",
    429: "too_many_requests",
}


def error_response(
    status_code: int,
    code: str,
    message: str,
    details: Any | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    request_id = get_request_id()
    all_headers = dict(headers or {})
    if request_id:
        all_headers[REQUEST_ID_HEADER] = request_id
    return JSONResponse(
        status_code=status_code,
        content=error_payload(code, message, details, request_id),
        headers=all_headers,
    )


def validation_details(exc: RequestValidationError) -> list[dict[str, str]]:
    """Field-by-field problems, e.g. {"field": "query.page", "message": "...", "type": "..."}."""
    return [
        {
            "field": ".".join(str(part) for part in err.get("loc", ())),
            "message": str(err.get("msg", "")),
            "type": str(err.get("type", "")),
        }
        for err in exc.errors()
    ]


# ---------------------------------------------------------------------------
# Handlers
# ---------------------------------------------------------------------------
async def _app_error(request: Request, exc: AppError) -> JSONResponse:
    if exc.status_code >= 500:
        logger.error("%s: %s", exc.code, exc.message)
    return error_response(exc.status_code, exc.code, exc.message, exc.details, headers=exc.headers)


async def _validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    return error_response(
        422, "validation_error", "Some input values are not valid.", validation_details(exc)
    )


async def _http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    code = _HTTP_CODES.get(exc.status_code, "http_error")
    if exc.status_code == 404 and exc.detail == "Not Found":
        message = "This address does not exist."
    elif isinstance(exc.detail, str):
        message = exc.detail
    else:
        message = "The request could not be processed."
    return error_response(exc.status_code, code, message, headers=getattr(exc, "headers", None))


async def _integrity_error(request: Request, exc: IntegrityError) -> JSONResponse:
    # Log which database rule was hit (server side only); the caller gets a generic message
    diag = getattr(getattr(exc, "orig", None), "diag", None)
    constraint = getattr(diag, "constraint_name", None)
    logger.warning("Database constraint violated: %s", constraint or type(exc.orig).__name__)
    return error_response(409, ConflictError.code, ConflictError.default_message)


def register_exception_handlers(app: FastAPI) -> None:
    """Attach all handlers. Unexpected crashes (500) are handled by RequestContextMiddleware."""
    app.add_exception_handler(AppError, _app_error)
    app.add_exception_handler(RequestValidationError, _validation_error)
    app.add_exception_handler(StarletteHTTPException, _http_error)
    app.add_exception_handler(IntegrityError, _integrity_error)
