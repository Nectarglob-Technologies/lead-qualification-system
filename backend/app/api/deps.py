"""Shared inputs for endpoints (FastAPI dependencies).

def list_things(session: SessionDep, paging: PageDep): ...

def admin_thing(user: Annotated[StaffUser, Depends(require_roles("admin"))]): ...
def my_profile(user: CurrentUser): ...
def ai_thing(gateway: AIGatewayDep): ...
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session

from app.ai.gateway import AIGateway, build_gateway
from app.api.schemas.common import PageParams
from app.core.errors import ForbiddenError, UnauthorizedError
from app.core.tokens import TokenError, decode_access_token
from app.db.session import get_db
from app.models import StaffUser

# One database session per request, always closed afterwards (from Step 2)
SessionDep = Annotated[Session, Depends(get_db)]


def page_params(
    request: Request,
    page: Annotated[int, Query(ge=1, description="Page number, starting at 1")] = 1,
    page_size: Annotated[
        int | None, Query(ge=1, description="Items per page (default and maximum are configurable)")
    ] = None,
) -> PageParams:
    settings = request.app.state.settings
    size = page_size or settings.page_size_default
    if size > settings.page_size_max:
        raise RequestValidationError(
            [
                {
                    "type": "less_than_equal",
                    "loc": ("query", "page_size"),
                    "msg": f"Input should be less than or equal to {settings.page_size_max}",
                    "input": page_size,
                }
            ]
        )
    return PageParams(page=page, page_size=size)


PageDep = Annotated[PageParams, Depends(page_params)]


# ---------------------------------------------------------------------------
# Login (Step 4)
# ---------------------------------------------------------------------------
# Reads "Authorization: Bearer <token>". tokenUrl powers the "Authorize" button on /docs.
# auto_error=False: a missing token is reported in our standard error format, not FastAPI's.
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/token", auto_error=False)


def get_current_user(
    request: Request,
    session: SessionDep,
    token: Annotated[str | None, Depends(oauth2_scheme)],
) -> StaffUser:
    """The logged-in staff user, or a 401 error in the standard format."""
    if not token:
        raise UnauthorizedError("Please log in.")
    try:
        claims = decode_access_token(token, request.app.state.settings)
    except TokenError as exc:
        if exc.expired:
            raise UnauthorizedError("Your session has expired. Please log in again.") from exc
        raise UnauthorizedError("The login token is not valid. Please log in again.") from exc

    user = session.get(StaffUser, claims.user_id)
    credential = user.credential if user else None
    if (
        user is None
        or credential is None
        or not user.is_active
        or credential.token_version != claims.token_version
    ):
        raise UnauthorizedError("Your session is no longer valid. Please log in again.")
    request.state.user_id = user.id
    return user


CurrentUser = Annotated[StaffUser, Depends(get_current_user)]


def require_roles(*roles: str):
    """Dependency that allows only the given roles, e.g. Depends(require_roles("admin"))."""
    allowed = {str(r) for r in roles}

    def checker(user: CurrentUser) -> StaffUser:
        if user.role not in allowed:
            raise ForbiddenError("Your role does not allow this action.")
        return user

    return checker


# ---------------------------------------------------------------------------
# AI gateway (Step 5)
# ---------------------------------------------------------------------------
def get_ai_gateway(request: Request) -> AIGateway:
    """One gateway per app, created on first use with the app's settings."""
    gateway = getattr(request.app.state, "ai_gateway", None)
    if gateway is None:
        gateway = build_gateway(request.app.state.settings)
        request.app.state.ai_gateway = gateway
    return gateway


AIGatewayDep = Annotated[AIGateway, Depends(get_ai_gateway)]
