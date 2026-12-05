"""Password hashing (Argon2 via pwdlib)."""

from __future__ import annotations

import pytest

pytest.importorskip("pwdlib")

from app.core.passwords import burn_verification_time, hash_password, verify_password  # noqa: E402


def test_hash_is_argon2_and_not_the_password():
    hashed = hash_password("Blue-River-42!")
    assert hashed.startswith("$argon2")
    assert "Blue-River-42!" not in hashed


def test_same_password_gives_different_hashes():
    assert hash_password("Blue-River-42!") != hash_password("Blue-River-42!")


def test_verify_correct_and_wrong():
    hashed = hash_password("Blue-River-42!")
    assert verify_password("Blue-River-42!", hashed)[0] is True
    assert verify_password("blue-river-42!", hashed)[0] is False


def test_corrupted_hash_counts_as_wrong():
    assert verify_password("anything", "not-a-real-hash") == (False, None)


def test_burn_verification_time_does_not_raise():
    burn_verification_time("whatever")
