"""Login tokens: valid, expired, tampered, wrong key, wrong type, missing claims."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import jwt
import pytest

from app.core.config import Settings
from app.core.tokens import (
    ALGORITHM,
    ISSUER,
    TokenError,
    create_access_token,
    decode_access_token,
)

KEY = "unit-test-secret-key-0123456789-abcdefghijkl"


def settings(**overrides) -> Settings:
    values = {"jwt_secret_key": KEY, "access_token_minutes": 60}
    values.update(overrides)
    return Settings(_env_file=None, **values)


def test_round_trip():
    user_id = uuid.uuid4()
    token, expires = create_access_token(
        user_id=user_id, role="counsellor", token_version=3, settings=settings()
    )
    claims = decode_access_token(token, settings())
    assert claims.user_id == user_id
    assert claims.role == "counsellor"
    assert claims.token_version == 3
    assert abs((claims.expires_at - expires).total_seconds()) < 1
    assert 59 * 60 < (expires - datetime.now(UTC)).total_seconds() <= 60 * 60


def test_token_lifetime_follows_settings():
    _, expires = create_access_token(
        user_id=uuid.uuid4(),
        role="admin",
        token_version=0,
        settings=settings(access_token_minutes=15),
    )
    assert (expires - datetime.now(UTC)).total_seconds() <= 15 * 60


def test_expired_token():
    token, _ = create_access_token(
        user_id=uuid.uuid4(),
        role="admin",
        token_version=0,
        settings=settings(),
        now=datetime.now(UTC) - timedelta(hours=2),
    )
    with pytest.raises(TokenError) as info:
        decode_access_token(token, settings())
    assert info.value.expired is True


def test_tampered_token():
    token, _ = create_access_token(
        user_id=uuid.uuid4(), role="counsellor", token_version=0, settings=settings()
    )
    header, payload, signature = token.split(".")
    tampered = f"{header}.{payload[:-2]}AA.{signature}"
    with pytest.raises(TokenError) as info:
        decode_access_token(tampered, settings())
    assert info.value.expired is False


def test_wrong_key_is_rejected():
    token, _ = create_access_token(
        user_id=uuid.uuid4(), role="admin", token_version=0, settings=settings()
    )
    with pytest.raises(TokenError):
        decode_access_token(
            token, settings(jwt_secret_key="another-secret-key-0123456789-xyz-abcd")
        )


def make_raw(**overrides) -> str:
    now = int(datetime.now(UTC).timestamp())
    payload = {
        "sub": str(uuid.uuid4()), "role": "admin", "ver": 0, "type": "access",
        "iss": ISSUER, "iat": now, "exp": now + 600,
    }  # fmt: skip
    payload.update(overrides)
    payload = {k: v for k, v in payload.items() if v is not None}
    return jwt.encode(payload, KEY, algorithm=ALGORITHM)


@pytest.mark.parametrize(
    "overrides",
    [
        {"type": "refresh"},
        {"iss": "someone-else"},
        {"sub": "not-a-uuid"},
        {"ver": None},
        {"role": None},
        {"exp": None},
    ],
)
def test_invalid_claims_are_rejected(overrides):
    with pytest.raises(TokenError):
        decode_access_token(make_raw(**overrides), settings())


def test_unsigned_token_is_rejected():
    now = int(datetime.now(UTC).timestamp())
    payload = {"sub": str(uuid.uuid4()), "role": "admin", "ver": 0, "type": "access",
               "iss": ISSUER, "iat": now, "exp": now + 600}  # fmt: skip
    unsigned = jwt.encode(payload, None, algorithm="none")
    with pytest.raises(TokenError):
        decode_access_token(unsigned, settings())


def test_garbage_is_rejected():
    for value in ("", "abc", "a.b.c", "Bearer xyz"):
        with pytest.raises(TokenError):
            decode_access_token(value, settings())
