"""Helpers used by Alembic (backend/migrations/env.py) and scripts/migrate.py.

Kept separate from env.py so they can be unit-tested without a database or Alembic.
"""

from __future__ import annotations

import re

VERSION_TABLE = "alembic_version"

# Commands that write to the database (they get the version-table permission fix).
WRITE_COMMANDS = frozenset({"stamp", "upgrade", "downgrade"})

# Placeholder URL for offline SQL preview: only the dialect matters, nothing connects.
OFFLINE_PREVIEW_URL = "postgresql+psycopg://preview@localhost/preview"

_IDENTIFIER = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")


def quote_identifier(name: str) -> str:
    """Quote a PostgreSQL role/schema name, accepting only plain lower-case identifiers."""
    if not _IDENTIFIER.match(name):
        raise ValueError(
            f"Unsafe database identifier {name!r}: use lower-case letters, digits and _ only"
        )
    return f'"{name}"'


def version_table_permission_sql(schema: str, app_role: str) -> list[str]:
    """SQL that makes lq.alembic_version read-only for the application login.

    The admin login owns the table (it created it), so only migrations can change the
    recorded version. The application can still read it, for diagnostics.
    """
    table = f"{quote_identifier(schema)}.{quote_identifier(VERSION_TABLE)}"
    role = quote_identifier(app_role)
    return [
        f"REVOKE ALL ON TABLE {table} FROM {role}",
        f"GRANT SELECT ON TABLE {table} TO {role}",
    ]
