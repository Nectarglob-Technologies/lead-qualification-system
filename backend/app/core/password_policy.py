"""Password rules: at least 10 characters, not the email, not a very common password."""

from __future__ import annotations

MIN_LENGTH = 10
MAX_LENGTH = 128  # long enough for passphrases; limits hashing work on huge inputs

# Small list of very common passwords (exact match, case-insensitive)
COMMON_PASSWORDS = frozenset(
    {
        "password", "password1", "password12", "password123", "password@123", "passw0rd",
        "1234567890", "12345678910", "0123456789", "qwertyuiop", "qwerty1234", "qwerty@123",
        "iloveyou123", "welcome123", "welcome@123", "admin12345", "admin@1234", "admin@12345",
        "letmein123", "abcdefghij", "abc1234567", "1q2w3e4r5t", "aaaaaaaaaa", "india@1234",
        "india12345", "changeme123", "trustno1234", "superman123", "football123", "monkey1234",
    }
)  # fmt: skip


def password_problems(password: str, email: str | None = None) -> list[str]:
    """Return a list of rule violations (empty list = password is acceptable)."""
    problems: list[str] = []
    if len(password) < MIN_LENGTH:
        problems.append(f"Password must be at least {MIN_LENGTH} characters long.")
    if len(password) > MAX_LENGTH:
        problems.append(f"Password must be at most {MAX_LENGTH} characters long.")
    if password.strip() != password:
        problems.append("Password must not start or end with a space.")
    lowered = password.lower()
    if lowered in COMMON_PASSWORDS:
        problems.append("This password is too common. Choose something harder to guess.")
    if len(set(password)) < 4:
        problems.append("Password must contain at least 4 different characters.")
    if email:
        email_l = email.strip().lower()
        local_part = email_l.split("@", 1)[0]
        if lowered == email_l or (len(local_part) >= 4 and lowered == local_part):
            problems.append("Password must not be the same as your email address.")
    return problems
