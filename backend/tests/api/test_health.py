"""Health endpoints, with the database and Memurai checks simulated."""

from __future__ import annotations

import pytest

from app.core import health
from app.core.health import ComponentHealth, short_error


@pytest.fixture
def deps(monkeypatch):
    """Control what the database / Memurai checks report."""
    state = {"db": True, "redis": True, "migration": "0001"}

    def db():
        return ComponentHealth(state["db"], 1.5, None if state["db"] else "OperationalError: down")

    def rd():
        return ComponentHealth(
            state["redis"], 0.8, None if state["redis"] else "ConnectionError: refused"
        )

    monkeypatch.setattr(health, "check_database", db)
    monkeypatch.setattr(health, "check_redis", rd)
    monkeypatch.setattr(health, "migration_version", lambda: state["migration"])
    return state


def test_live_needs_no_dependencies(client, deps):
    deps["db"] = deps["redis"] = False
    response = client.get("/health/live")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_ready_when_everything_works(client, deps):
    response = client.get("/health/ready")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["checks"]["database"]["ok"] and body["checks"]["redis"]["ok"]


@pytest.mark.parametrize("down", ["db", "redis"])
def test_ready_returns_503_when_a_dependency_is_down(client, deps, down):
    deps[down] = False
    response = client.get("/health/ready")
    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "unavailable"
    name = "database" if down == "db" else "redis"
    assert body["checks"][name]["ok"] is False
    assert body["checks"][name]["error"]


def test_full_health_details(client, deps):
    body = client.get("/health").json()
    assert body["status"] == "ok"
    assert body["migration_version"] == "0001"
    assert body["environment"] == "test"
    assert body["app"] == "Lead Qualification Agent"
    assert body["version"]


def test_full_health_skips_migration_when_database_down(client, deps):
    deps["db"] = False
    response = client.get("/health")
    assert response.status_code == 503
    assert response.json()["migration_version"] is None


def test_health_errors_are_short_and_masked():
    exc = RuntimeError('connection to "postgresql://lq_app:Secret1@localhost/db" failed\nline two')
    text = short_error(exc)
    assert "Secret1" not in text
    assert "line two" not in text
    assert text.startswith("RuntimeError:")
    assert len(text) <= 200
