"""Connection checks for PostgreSQL and Memurai/Redis.

Used by scripts/check_env.py now, and by the API health check in Step 3.
Each check returns a CheckResult instead of raising, so callers can report every problem at once.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field

from app.core.config import Settings

EXPECTED_LQ_TABLES = 44  # baseline plus staff/import, WhatsApp and email migrations
MIN_PGVECTOR_VERSION = "0.5.0"
REQUIRED_EXTENSIONS = ("vector", "citext", "pg_trgm")


@dataclass
class CheckResult:
    name: str
    ok: bool
    detail: str = ""
    warnings: list[str] = field(default_factory=list)


def version_at_least(actual: str, minimum: str) -> bool:
    """Compare dotted versions like '0.8.0' >= '0.5.0' (ignores suffixes such as '-dev')."""

    def parts(v: str) -> tuple[int, ...]:
        nums = []
        for piece in v.split("."):
            digits = "".join(ch for ch in piece if ch.isdigit())
            nums.append(int(digits) if digits else 0)
        return tuple(nums)

    a, m = parts(actual), parts(minimum)
    length = max(len(a), len(m))
    return a + (0,) * (length - len(a)) >= m + (0,) * (length - len(m))


def check_database(settings: Settings) -> CheckResult:
    """Connect as the app user and confirm the lq schema, tables and extensions are in place."""
    name = "PostgreSQL"
    try:
        import psycopg
    except ImportError:
        return CheckResult(name, False, "psycopg is not installed (run scripts\\setup.ps1)")

    try:
        with (
            psycopg.connect(**settings.psycopg_connect_kwargs) as conn,
            conn.cursor() as cur,
        ):
            cur.execute(
                "SELECT current_user, current_database(), current_setting('server_version')"
            )
            user, db, server_version = cur.fetchone()

            # alembic_version (created by migrations) is not an application table
            cur.execute(
                "SELECT count(*) FROM pg_tables"
                " WHERE schemaname = 'lq' AND tablename <> 'alembic_version'"
            )
            table_count = cur.fetchone()[0]

            cur.execute(
                "SELECT extname, extversion FROM pg_extension WHERE extname = ANY(%s)",
                (list(REQUIRED_EXTENSIONS),),
            )
            extensions = dict(cur.fetchall())

            cur.execute("SHOW search_path")
            search_path = cur.fetchone()[0]
    except Exception as exc:  # noqa: BLE001 - report any connection problem clearly
        return CheckResult(name, False, f"cannot connect: {exc}".strip())

    result = CheckResult(
        name,
        True,
        f"{db} as {user} (PostgreSQL {server_version}), {table_count} tables in schema lq",
    )

    if table_count != EXPECTED_LQ_TABLES:
        result.ok = False
        hint = (
            " - a migration is not applied yet: run scripts\\migrate.ps1 upgrade"
            if EXPECTED_LQ_TABLES - 2 <= table_count < EXPECTED_LQ_TABLES
            else " - did 01_lead_qualification_schema.sql run?"
        )
        result.warnings.append(
            f"expected {EXPECTED_LQ_TABLES} tables in schema lq, found {table_count}{hint}"
        )
    missing = [ext for ext in REQUIRED_EXTENSIONS if ext not in extensions]
    if missing:
        result.ok = False
        result.warnings.append(f"missing extensions: {', '.join(missing)}")
    vector_version = extensions.get("vector")
    if vector_version and not version_at_least(vector_version, MIN_PGVECTOR_VERSION):
        result.ok = False
        result.warnings.append(
            f"pgvector {vector_version} is too old; {MIN_PGVECTOR_VERSION} or later is needed"
        )
    if search_path.replace('"', "").split(",")[0].strip() != "lq":
        result.warnings.append(
            f"search_path is '{search_path}'; expected 'lq, public'"
            " - did 04_grant_app_user.sql run?"
        )
    return result


def check_redis(settings: Settings) -> CheckResult:
    """Ping Memurai/Redis and do a short write/read round trip."""
    name = "Memurai / Redis"
    try:
        import redis
    except ImportError:
        return CheckResult(name, False, "redis package is not installed (run scripts\\setup.ps1)")

    try:
        client = redis.Redis.from_url(
            settings.redis_url, socket_connect_timeout=3, socket_timeout=3, decode_responses=True
        )
        client.ping()
        info = client.info("server")
        key = f"lq:healthcheck:{uuid.uuid4().hex}"
        client.set(key, "ok", ex=10)
        round_trip = client.get(key)
        client.delete(key)
    except Exception as exc:  # noqa: BLE001
        return CheckResult(
            name,
            False,
            f"cannot connect to {settings.redis_url}: {exc} - is the Memurai service running?",
        )

    server = "Memurai" if any("memurai" in str(v).lower() for v in info.values()) else "Redis"
    version = info.get("redis_version", "unknown")
    if round_trip != "ok":
        return CheckResult(name, False, "connected, but write/read test failed")
    return CheckResult(name, True, f"{server} at {settings.redis_url} (Redis API {version})")
