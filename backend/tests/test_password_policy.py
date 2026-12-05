"""Password rules."""

from __future__ import annotations

import pytest

from app.core.password_policy import MAX_LENGTH, password_problems


@pytest.mark.parametrize("good", ["Blue-River-42!", "correct horse battery", "Yangpoo#Admissions7"])
def test_good_passwords_pass(good):
    assert password_problems(good, "anjali@example.com") == []


@pytest.mark.parametrize(
    ("password", "fragment"),
    [
        ("short1!", "at least 10"),
        ("x" * (MAX_LENGTH + 1), "at most"),
        ("Password123", "too common"),
        ("password@123", "too common"),
        ("aaaaaaaaaaaa", "4 different"),
        (" leading-space-pass", "space"),
        ("anjali@example.com", "email"),
        ("ANJALI@EXAMPLE.COM", "email"),
        ("anjalirao1", None),  # not equal to the local part "anjali": allowed
    ],
)
def test_bad_passwords_are_explained(password, fragment):
    problems = password_problems(password, "anjali@example.com")
    if fragment is None:
        assert problems == []
    else:
        assert any(fragment in p for p in problems), problems


def test_password_equal_to_email_local_part_is_rejected():
    assert password_problems("anjalirao12", "anjalirao12@example.com")
