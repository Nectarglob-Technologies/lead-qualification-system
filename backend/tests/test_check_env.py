"""Helpers used by the environment check."""

from __future__ import annotations

from scripts import check_env

from app.core.connectivity import version_at_least


def test_python_version_rules():
    assert check_env.check_python((3, 12, 4)) == (True, "3.12.4")
    assert check_env.check_python((3, 13, 0))[0] is True
    ok, detail = check_env.check_python((3, 11, 9))
    assert ok is False
    assert "3.12 or later" in detail


def test_status_lines_are_plain_ascii():
    for state in (True, False, None):
        text = check_env.line(state, "PostgreSQL", "detail")
        assert text.isascii()
    assert check_env.line(True, "X").startswith("[ OK ]")
    assert check_env.line(False, "X").startswith("[FAIL]")
    assert check_env.line(None, "X").startswith("[WARN]")


def test_pgvector_version_comparison():
    assert version_at_least("0.8.0", "0.5.0")
    assert version_at_least("0.5.0", "0.5.0")
    assert version_at_least("0.5.1", "0.5")
    assert not version_at_least("0.4.4", "0.5.0")
    assert version_at_least("0.7.0-dev", "0.5.0")
