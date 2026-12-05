"""Password hashing with Argon2 (pwdlib). Only hashes are stored, never passwords."""

from __future__ import annotations

from functools import lru_cache

from pwdlib import PasswordHash
from pwdlib.hashers.argon2 import Argon2Hasher

_hasher = PasswordHash((Argon2Hasher(),))


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str) -> tuple[bool, str | None]:
    """Check a password. Returns (is_correct, new_hash_or_None).

    new_hash is set when the stored hash uses outdated settings and should be replaced.
    A malformed stored hash counts as a wrong password (never raises).
    """
    try:
        return _hasher.verify_and_update(password, password_hash)
    except Exception:  # noqa: BLE001 - corrupted hash: treat as not matching
        return False, None


@lru_cache
def _dummy_hash() -> str:
    return _hasher.hash("dummy-password-for-timing-only")


def burn_verification_time(password: str) -> None:
    """Do the same work as a real check, so an unknown email takes as long as a wrong password
    (stops attackers from discovering which emails exist by timing the response)."""
    verify_password(password, _dummy_hash())
