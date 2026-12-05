"""Lead import batches: new table lq.import_batch, plus a link from imported rows to their batch.

Revision ID: 0003
Revises: 0002
Created: 2026-11-21

Adds ONE new table and TWO new optional columns. No existing column, index, constraint or row
is changed or removed.

- lq.import_batch: one row per uploaded file (leads or CRM history), with the column mapping
  used, row counts and the per-row report, so an import can be reviewed later.
- lq.lead_source_record.import_batch_id and lq.crm_history.import_batch_id: which batch each
  imported row came from. Empty for rows that existed before (all existing rows stay as they
  are). If a batch is ever deleted, the link is set to empty; the imported rows stay.
- The application login (DB_USER, normally lq_app) gets read/write access to the new table.

Preview (no database connection):   scripts\\migrate.ps1 upgrade 0002:0003 --sql
Apply:                               scripts\\migrate.ps1 upgrade
Undo (drops exactly these):          scripts\\migrate.ps1 downgrade 0002
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from app.core.config import get_settings
from app.db.migration_support import quote_identifier

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCHEMA = "lq"
TABLE = "import_batch"
LINKED = ("lead_source_record", "crm_history")


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("file_name", sa.Text(), nullable=False),
        sa.Column("checksum", sa.Text(), nullable=False),
        sa.Column(
            "column_map",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("status", sa.Text(), nullable=False, server_default=sa.text("'previewed'")),
        sa.Column("total_rows", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("imported_rows", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("rejected_rows", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column(
            "report", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")
        ),
        sa.Column(
            "uploaded_by", sa.Uuid(), sa.ForeignKey(f"{SCHEMA}.staff_user.id"), nullable=True
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint("kind IN ('leads','crm_history')", name="import_batch_kind_check"),
        sa.CheckConstraint(
            "status IN ('previewed','imported','failed')", name="import_batch_status_check"
        ),
        sa.CheckConstraint(
            "total_rows >= 0 AND imported_rows >= 0 AND rejected_rows >= 0",
            name="import_batch_counts_check",
        ),
        schema=SCHEMA,
    )
    op.create_index("ix_import_batch_created", TABLE, [sa.text("created_at DESC")], schema=SCHEMA)
    for table in LINKED:
        op.add_column(
            table,
            sa.Column(
                "import_batch_id",
                sa.BigInteger(),
                sa.ForeignKey(f"{SCHEMA}.{TABLE}.id", ondelete="SET NULL"),
                nullable=True,
            ),
            schema=SCHEMA,
        )
        op.create_index(f"ix_{table}_import_batch", table, ["import_batch_id"], schema=SCHEMA)
    app_role = quote_identifier(get_settings().db_user)
    op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE {SCHEMA}.{TABLE} TO {app_role}")


def downgrade() -> None:
    for table in LINKED:
        op.drop_index(f"ix_{table}_import_batch", table_name=table, schema=SCHEMA)
        op.drop_column(table, "import_batch_id", schema=SCHEMA)
    op.drop_table(TABLE, schema=SCHEMA)  # also removes its index, constraints and grants
