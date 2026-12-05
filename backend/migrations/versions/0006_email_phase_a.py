"""Email Phase A: email events (clicks, opens, bounces, replies, unsubscribes) and the
position of the last check of the LQA mailbox folder.

Revision ID: 0006
Revises: 0005
Created: 2026-11-26

Adds two new tables only. No existing table, column or row is changed: sends use the existing
lq.touchpoint (statuses sending / sent / clicked / bounced / replied already exist), emails the
existing lq.conversation / lq.message, consent the existing lq.consent_record.

    lq.email_event   one row per click / open / bounce / reply / unsubscribe; event_key is
                     unique, so the same mailbox message or confirmation is never counted twice
    lq.mailbox_sync  per mailbox + folder: the folder id and Microsoft Graph's delta link
                     (where the last check stopped), so each message is read once

Preview (no database connection): scripts\\migrate.ps1 upgrade 0005:0006 --sql
Apply only when approved:            scripts\\migrate.ps1 upgrade
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from app.core.config import get_settings
from app.db.migration_support import quote_identifier

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCHEMA = "lq"
EVENT = "email_event"
SYNC = "mailbox_sync"
KINDS = "'click','open','bounce','reply','unsubscribe'"


def upgrade() -> None:
    op.create_table(
        EVENT,
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("event_key", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column(
            "lead_id",
            sa.Uuid(),
            sa.ForeignKey(f"{SCHEMA}.lead.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "touchpoint_id",
            sa.BigInteger(),
            sa.ForeignKey(f"{SCHEMA}.touchpoint.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "message_id",
            sa.BigInteger(),
            sa.ForeignKey(f"{SCHEMA}.message.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("provider_message_id", sa.Text(), nullable=True),
        sa.Column("counted", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column(
            "detail",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.UniqueConstraint("event_key", name="uq_email_event_key"),
        sa.CheckConstraint(f"kind IN ({KINDS})", name="email_event_kind_check"),
        schema=SCHEMA,
    )
    op.create_index("ix_email_event_lead", EVENT, ["lead_id", "kind", "occurred_at"], schema=SCHEMA)

    op.create_table(
        SYNC,
        sa.Column("mailbox", sa.Text(), nullable=False),
        sa.Column("folder", sa.Text(), nullable=False),
        sa.Column("folder_id", sa.Text(), nullable=True),
        sa.Column("delta_link", sa.Text(), nullable=True),
        sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("mailbox", "folder", name="pk_mailbox_sync"),
        schema=SCHEMA,
    )

    app_role = quote_identifier(get_settings().db_user)
    for table in (EVENT, SYNC):
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE {SCHEMA}.{table} TO {app_role}")


def downgrade() -> None:
    op.drop_table(SYNC, schema=SCHEMA)
    op.drop_index("ix_email_event_lead", table_name=EVENT, schema=SCHEMA)
    op.drop_table(EVENT, schema=SCHEMA)
