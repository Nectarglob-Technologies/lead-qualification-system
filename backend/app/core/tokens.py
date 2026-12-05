"""Login tokens (JWT, signed with JWT_SECRET_KEY using HS256).

A token says: "staff user X with role Y, token version N, valid until T".
It is checked on every request; changing token_version (logout, password change)
makes every older token for that user invalid immediately.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import jwt

if TYPE_CHECKING:
    from app.core.config import Settings

ALGORITHM = "HS256"
ISSUER = "lead-qualification"
TOKEN_TYPE = "access"
LEEWAY_SECONDS = 10  # tolerate small clock differences


class TokenError(Exception):
    """The token is missing, invalid, expired or of the wrong kind."""

    def __init__(self, message: str, expired: bool = False) -> None:
        super().__init__(message)
        self.expired = expired


@dataclass(frozen=True)
class TokenClaims:
    user_id: uuid.UUID
    role: str
    token_version: int
    expires_at: datetime
    token_id: str


def create_access_token(
    *,
    user_id: uuid.UUID,
    role: str,
    token_version: int,
    settings: Settings,
    now: datetime | None = None,
) -> tuple[str, datetime]:
    """Return (token, expires_at)."""
    issued = now or datetime.now(UTC)
    expires = issued + timedelta(minutes=settings.access_token_minutes)
    payload = {
        "sub": str(user_id),
        "role": role,
        "ver": token_version,
        "type": TOKEN_TYPE,
        "iss": ISSUER,
        "iat": int(issued.timestamp()),
        "exp": int(expires.timestamp()),
        "jti": uuid.uuid4().hex,
    }
    token = jwt.encode(payload, settings.jwt_secret_key.get_secret_value(), algorithm=ALGORITHM)
    return token, expires


def decode_access_token(token: str, settings: Settings) -> TokenClaims:
    """Verify signature, expiry, issuer and type; return the claims or raise TokenError."""
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret_key.get_secret_value(),
            algorithms=[ALGORITHM],
            issuer=ISSUER,
            leeway=LEEWAY_SECONDS,
            options={"require": ["sub", "exp", "iat", "iss", "type", "ver", "role"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise TokenError("The login token has expired.", expired=True) from exc
    except jwt.InvalidTokenError as exc:
        raise TokenError("The login token is not valid.") from exc

    if payload.get("type") != TOKEN_TYPE:
        raise TokenError("The login token is not valid.")
    try:
        return TokenClaims(
            user_id=uuid.UUID(str(payload["sub"])),
            role=str(payload["role"]),
            token_version=int(payload["ver"]),
            expires_at=datetime.fromtimestamp(int(payload["exp"]), tz=UTC),
            token_id=str(payload.get("jti", "")),
        )
    except (ValueError, TypeError) as exc:
        raise TokenError("The login token is not valid.") from exc
