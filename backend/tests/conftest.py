"""Shared test setup.

Integration tests (marked @pytest.mark.integration) need the real PostgreSQL database and
Memurai. They are skipped unless you run:  scripts\\test.ps1 -Integration
(which passes --integration to pytest).

Live tests (marked @pytest.mark.live) make real calls with the settings in .env: paid calls
to Azure AI Foundry, and read-only calls to the Dataverse sandbox (tests/live/test_crm_live.py).
They are skipped unless you run:  scripts\\test.ps1 -Live
"""

from __future__ import annotations

import pytest


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--integration",
        action="store_true",
        default=False,
        help="also run tests that need PostgreSQL and Memurai",
    )
    parser.addoption(
        "--live",
        action="store_true",
        default=False,
        help="also run tests that call Azure AI Foundry / Dataverse for real",
    )


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    skip_integration = pytest.mark.skip(reason="needs --integration (real PostgreSQL and Memurai)")
    skip_live = pytest.mark.skip(reason="needs --live (real Azure AI Foundry / Dataverse calls)")
    for item in items:
        if "integration" in item.keywords and not config.getoption("--integration"):
            item.add_marker(skip_integration)
        if "live" in item.keywords and not config.getoption("--live"):
            item.add_marker(skip_live)
