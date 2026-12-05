"""Login endpoints.

POST /api/v1/auth/login            {email, password} -> token        (open, rate-limited)
POST /api/v1/auth/token            same, as a form (used by the /docs "Authorize" button)
GET  /api/v1/auth/me               your profile                      (logged in)
POST /api/v1/auth/change-password  {current_password, new_password}  (logged in)
POST /api/v1/auth/logout           invalidates all your tokens       (logged in)
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response, status
from fastapi.security import OAuth2PasswordRequestForm

from app.api.deps import CurrentUser, SessionDep
from app.api.schemas.auth import ChangePasswordIn, LoginIn, MeOut, TokenOut
from app.api.schemas.common import ErrorResponse
from app.core import rate_limit
from app.core.errors import TooManyRequestsError
from app.services import auth_service
from app.services.auth_service import LoginResult

router = APIRouter(prefix="/auth", tags=["Login"])

ERRORS_401 = {401: {"model": ErrorResponse, "description": "Not logged in or token not valid"}}


def client_address(request: Request) -> str:
    """Address used for the login rate limit."""
    return request.client.host if request.client else "unknown"


def _check_login_rate(request: Request) -> None:
    settings = request.app.state.settings
    result = rate_limit.hit(
        f"login:{client_address(request)}", settings.login_rate_limit_per_minute, 60
    )
    if not result.allowed:
        raise TooManyRequestsError(
            "Too many login attempts. Please wait a minute and try again.",
            headers={"Retry-After": str(result.retry_after)},
        )


def _token_out(result: LoginResult) -> TokenOut:
    seconds = max(0, int((result.expires_at - datetime.now(UTC)).total_seconds()))
    return TokenOut(
        access_token=result.access_token,
        expires_at=result.expires_at,
        expires_in=seconds,
        user=MeOut.model_validate(result.user),
    )


def _login(request: Request, session, email: str, password: str) -> TokenOut:
    _check_login_rate(request)
    result = auth_service.authenticate(
        session, email, password, request.app.state.settings, client_address(request)
    )
    return _token_out(result)


LOGIN_RESPONSES = {
    **ERRORS_401,
    429: {"model": ErrorResponse, "description": "Too many login attempts"},
}


@router.post("/login", response_model=TokenOut, responses=LOGIN_RESPONSES, summary="Log in")
def login(body: LoginIn, request: Request, session: SessionDep) -> TokenOut:
    return _login(request, session, body.email, body.password)


@router.post(
    "/token",
    response_model=TokenOut,
    responses=LOGIN_RESPONSES,
    summary="Log in (form) - used by the Authorize button on /docs",
)
def login_form(
    form: Annotated[OAuth2PasswordRequestForm, Depends()], request: Request, session: SessionDep
) -> TokenOut:
    # In the Authorize dialog, enter your EMAIL in the "username" field
    return _login(request, session, form.username, form.password)


@router.get("/me", response_model=MeOut, responses=ERRORS_401, summary="Your profile")
def me(user: CurrentUser) -> MeOut:
    return MeOut.model_validate(user)


@router.post(
    "/change-password",
    response_model=TokenOut,
    responses={**ERRORS_401, 400: {"model": ErrorResponse, "description": "Rules not met"}},
    summary="Change your password (returns a new token; old tokens stop working)",
)
def change_password(
    body: ChangePasswordIn, request: Request, session: SessionDep, user: CurrentUser
) -> TokenOut:
    result = auth_service.change_password(
        session, user, body.current_password, body.new_password, request.app.state.settings
    )
    return _token_out(result)


@router.post(
    "/logout",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=ERRORS_401,
    summary="Log out everywhere (all your tokens stop working)",
)
def logout(session: SessionDep, user: CurrentUser) -> Response:
    auth_service.logout(session, user)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
