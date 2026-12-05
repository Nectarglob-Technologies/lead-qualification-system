"""Alembic environment: how migrations connect to the database.

- Connects with the ADMIN login (DB_ADMIN_USER / DB_ADMIN_PASSWORD in .env), because the
  application login lq_app is not allowed to change table structure.
- Keeps its version table in the lq schema (lq.alembic_version).
- After stamp / upgrade / downgrade, makes lq.alembic_version READ-ONLY for the application
  login, in the same transaction (see app/db/migration_support.py).
- Offline mode (scripts\\migrate.ps1 <command> --sql) prints the SQL and never connects.
- Compares against our models (app.models) when generating a new migration.
"""

from __future__ import annotations

from logging.config import fileConfig

from alembic import context
from sqlalchemy import create_engine, pool, text

import app.models  # noqa: F401  (registers every model on Base.metadata)
from app.core.config import get_settings
from app.db.base import SCHEMA, Base
from app.db.migration_support import (
    OFFLINE_PREVIEW_URL,
    VERSION_TABLE,
    version_table_permission_sql,
)

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata

# Set by scripts/migrate.py: True only for stamp / upgrade / downgrade (never for current/history)
RESTRICT_VERSION_TABLE = bool(config.attributes.get("restrict_version_table", False))


def include_name(name, type_, parent_names):
    """Only look at our own schema."""
    if type_ == "schema":
        return name == SCHEMA
    return True


def include_object(obj, name, type_, reflected, compare_to):
    """Ignore Alembic's own table and objects the models do not describe on purpose."""
    return not (type_ == "table" and name == VERSION_TABLE)


COMMON_OPTIONS = dict(
    target_metadata=target_metadata,
    version_table=VERSION_TABLE,
    version_table_schema=SCHEMA,
    include_schemas=True,
    include_name=include_name,
    include_object=include_object,
    compare_type=True,
)


def restrict_version_table() -> None:
    """Make lq.alembic_version read-only for the application login (lq_app)."""
    for statement in version_table_permission_sql(SCHEMA, get_settings().db_user):
        context.execute(statement)


def run_migrations_offline() -> None:
    """Print the SQL instead of running it. No database connection is made."""
    context.configure(
        url=OFFLINE_PREVIEW_URL,  # only the dialect (PostgreSQL) matters here
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        **COMMON_OPTIONS,
    )
    with context.begin_transaction():
        context.run_migrations()
        if RESTRICT_VERSION_TABLE:
            restrict_version_table()


def run_migrations_online() -> None:
    engine = create_engine(get_settings().database_admin_url, poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(connection=connection, **COMMON_OPTIONS)
        with context.begin_transaction():
            context.run_migrations()
            if RESTRICT_VERSION_TABLE:
                exists = connection.execute(
                    text("SELECT to_regclass(:name) IS NOT NULL"),
                    {"name": f"{SCHEMA}.{VERSION_TABLE}"},
                ).scalar()
                if exists:
                    restrict_version_table()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
