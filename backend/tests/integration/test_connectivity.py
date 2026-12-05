"""Real connections to your PostgreSQL database and Memurai.

Run with:  scripts\\test.ps1 -Integration
Uses the settings in your .env file.
"""

from __future__ import annotations

import pytest

from app.core.config import get_settings
from app.core.connectivity import EXPECTED_LQ_TABLES, check_database, check_redis

pytestmark = pytest.mark.integration


def test_database_is_reachable_and_complete():
    result = check_database(get_settings())
    assert result.ok, f"{result.detail} {result.warnings}"
    assert f"{EXPECTED_LQ_TABLES} tables" in result.detail


def test_memurai_is_reachable():
    result = check_redis(get_settings())
    assert result.ok, result.detail
