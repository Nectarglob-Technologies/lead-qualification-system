"""Login credentials: new table lq.staff_credential (one row per staff user).

Revision ID: 0002
Revises: 0001
Created: 2026-11-20

Adds ONE new table. No existing table, column, index, constraint or row is changed.

- Password hashes (Argon2), lockout counters, last login and token version are kept in their
  own table, away from everyday staff queries. The staff_user table is not altered.
- The row is deleted automatically if the staff user is deleted (ON DELETE CASCADE).
- updated_at is kept current by the existing trigger function lq.touch_updated_at().
- The application login (DB_USER, normally lq_app) gets read/write access to this table only.

Preview (no database connection):   scripts\\migrate.ps1 upgrade 0001:0002 --sql
Apply:                               scripts\\migrate.ps1 upgrade
Undo (drops only this table):        scripts\\migrate.ps1 downgrade 0001
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from app.core.config import get_settings
from app.db.migration_support import quote_identifier

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCHEMA = "lq"
TABLE = "staff_credential"


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column(
            "staff_id",
            sa.Uuid(),
            sa.ForeignKey(f"{SCHEMA}.staff_user.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("password_hash", sa.Text(), nullable=False),
        sa.Column(
            "password_changed_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("failed_attempts", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("token_version", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint("failed_attempts >= 0", name="staff_credential_failed_attempts_check"),
        sa.CheckConstraint("token_version >= 0", name="staff_credential_token_version_check"),
        schema=SCHEMA,
    )
    op.execute(
        f"CREATE TRIGGER trg_staff_credential_updated BEFORE UPDATE ON {SCHEMA}.{TABLE} "
        f"FOR EACH ROW EXECUTE FUNCTION {SCHEMA}.touch_updated_at()"
    )
    # Explicit grant (default privileges also cover this when migrations run as postgres)
    app_role = quote_identifier(get_settings().db_user)
    op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE {SCHEMA}.{TABLE} TO {app_role}")


def downgrade() -> None:
    # Dropping the table also removes its trigger, constraints and grants
    op.drop_table(TABLE, schema=SCHEMA)
