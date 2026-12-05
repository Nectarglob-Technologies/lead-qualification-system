"""Health endpoints against your real PostgreSQL and Memurai (read-only)."""

from __future__ import annotations

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from app.main import create_app  # noqa: E402

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def client():
    with TestClient(create_app()) as c:
        yield c


def test_ready_with_real_database_and_memurai(client):
    response = client.get("/health/ready")
    assert response.status_code == 200, response.text
    checks = response.json()["checks"]
    assert checks["database"]["ok"] and checks["redis"]["ok"]


def latest_migration() -> str:
    """Newest revision in backend/migrations/versions (reads files only, no database)."""
    from pathlib import Path

    from alembic.config import Config
    from alembic.script import ScriptDirectory

    ini = Path(__file__).resolve().parents[2] / "alembic.ini"
    return ScriptDirectory.from_config(Config(str(ini))).get_current_head()


def test_full_health_reports_the_latest_migration(client):
    """Also fails if a migration file exists but was not applied yet."""
    body = client.get("/health").json()
    assert body["status"] == "ok"
    assert body["migration_version"] == latest_migration()  # "0002" since Step 4
