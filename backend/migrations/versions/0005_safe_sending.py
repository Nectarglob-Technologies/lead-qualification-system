"""Safe sending: a 'sending' touchpoint status and the time a worker claimed the message.

Revision ID: 0005
Revises: 0004
Created: 2026-11-26

A worker marks a message 'sending' (and saves that) before it calls the provider, so a crash
or a lost answer can never send the same message twice: a message left in 'sending' is marked
failed ("delivery unknown") and is never sent again. Used by WhatsApp now and email next.

Changes: the touchpoint status check allows 'sending'; one nullable column claimed_at. Existing
rows are not changed. The downgrade marks any message still 'sending' as failed (the old check
does not allow 'sending') before restoring the old check.

Preview (no database connection): scripts\\migrate.ps1 upgrade 0004:0005 --sql
Apply only when approved:            scripts\\migrate.ps1 upgrade
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCHEMA = "lq"
CHECK = "touchpoint_status_check"
OLD = (
    "'queued','sent','delivered','read','clicked','replied',"
    "'answered','no_answer','busy','failed','bounced','cancelled'"
)
NEW = OLD.replace("'queued',", "'queued','sending',", 1)


def upgrade() -> None:
    # op.f(): the name is final. Without it the project's naming convention would turn it into
    # "touchpoint_touchpoint_status_check_check", which does not exist in the database.
    op.drop_constraint(op.f(CHECK), "touchpoint", schema=SCHEMA, type_="check")
    op.create_check_constraint(op.f(CHECK), "touchpoint", f"status IN ({NEW})", schema=SCHEMA)
    op.add_column(
        "touchpoint",
        sa.Column("claimed_at", sa.DateTime(timezone=True), nullable=True),
        schema=SCHEMA,
    )
    op.create_index(
        "ix_touchpoint_sending",
        "touchpoint",
        ["claimed_at"],
        schema=SCHEMA,
        postgresql_where=sa.text("status = 'sending'"),
    )


def downgrade() -> None:
    op.drop_index("ix_touchpoint_sending", table_name="touchpoint", schema=SCHEMA)
    op.execute(
        f"UPDATE {SCHEMA}.touchpoint SET status = 'failed', "
        "error = 'Delivery unknown (marked failed by downgrade 0005)' WHERE status = 'sending'"
    )
    op.drop_column("touchpoint", "claimed_at", schema=SCHEMA)
    op.drop_constraint(op.f(CHECK), "touchpoint", schema=SCHEMA, type_="check")
    op.create_check_constraint(op.f(CHECK), "touchpoint", f"status IN ({OLD})", schema=SCHEMA)
