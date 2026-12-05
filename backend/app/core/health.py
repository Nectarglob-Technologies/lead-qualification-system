"""Lightweight health checks used by the /health endpoints.

Different from app/core/connectivity.py (used by check_env), which inspects the schema in
depth. These checks are quick and read-only: SELECT 1, a Memurai PING, and reading the
migration version from lq.alembic_version.
"""

from __future__ import annotations

import time
from dataclasses import dataclass

from sqlalchemy import text

from app.core.logging import redact_text
from app.core.redis import get_redis
from app.db.session import get_engine


@dataclass
class ComponentHealth:
    ok: bool
    latency_ms: float
    error: str | None = None


def short_error(exc: Exception) -> str:
    """First line of an error, masked and shortened (safe to show in a health response)."""
    first_line = (str(exc).strip().splitlines() or [""])[0]
    return redact_text(f"{type(exc).__name__}: {first_line}")[:200]


def _elapsed_ms(started: float) -> float:
    return round((time.perf_counter() - started) * 1000, 1)


def check_database() -> ComponentHealth:
    started = time.perf_counter()
    try:
        with get_engine().connect() as conn:
            conn.execute(text("SELECT 1"))
        return ComponentHealth(True, _elapsed_ms(started))
    except Exception as exc:  # noqa: BLE001 - any failure means "not ready"
        return ComponentHealth(False, _elapsed_ms(started), short_error(exc))


def check_redis() -> ComponentHealth:
    started = time.perf_counter()
    try:
        get_redis().ping()
        return ComponentHealth(True, _elapsed_ms(started))
    except Exception as exc:  # noqa: BLE001
        return ComponentHealth(False, _elapsed_ms(started), short_error(exc))


def migration_version() -> str | None:
    """Current Alembic version (e.g. '0001'), or None if not stamped or not readable."""
    try:
        with get_engine().connect() as conn:
            return conn.execute(text("SELECT version_num FROM lq.alembic_version")).scalar()
    except Exception:  # noqa: BLE001
        return None
