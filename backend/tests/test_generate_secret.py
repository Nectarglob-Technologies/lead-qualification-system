"""JWT secret generator: adds, fills, keeps or replaces the key line in .env."""

from __future__ import annotations

from scripts.generate_secret import KEY_NAME, new_secret, update_env_text


def test_new_secret_is_long_and_random():
    a, b = new_secret(), new_secret()
    assert a != b and len(a) >= 60


def test_adds_line_when_missing():
    text, outcome = update_env_text("APP_ENV=development\n", "S" * 64)
    assert outcome == "added"
    assert text == f"APP_ENV=development\n{KEY_NAME}={'S' * 64}\n"


def test_fills_empty_line_in_place():
    text, outcome = update_env_text("A=1\nJWT_SECRET_KEY=\nB=2\n", "NEWKEY")
    assert outcome == "filled"
    assert text == "A=1\nJWT_SECRET_KEY=NEWKEY\nB=2\n"


def test_keeps_existing_key_without_force():
    original = "JWT_SECRET_KEY=existing-value\n"
    text, outcome = update_env_text(original, "NEWKEY")
    assert (text, outcome) == (original, "kept")


def test_replaces_with_force():
    text, outcome = update_env_text("JWT_SECRET_KEY=old\n", "NEWKEY", force=True)
    assert (text, outcome) == ("JWT_SECRET_KEY=NEWKEY\n", "replaced")


def test_keeps_windows_line_endings():
    text, _ = update_env_text("A=1\r\nJWT_SECRET_KEY=\r\nB=2\r\n", "K")
    assert text == "A=1\r\nJWT_SECRET_KEY=K\r\nB=2\r\n"


def test_file_without_trailing_newline():
    text, outcome = update_env_text("A=1", "K")
    assert (text, outcome) == ("A=1\nJWT_SECRET_KEY=K\n", "added")
