"""WhatsApp identity mapping, webhook inbox, and provider delivery uniqueness.

Revision ID: 0004
Revises: 0003
Created: 2026-11-25

Adds two tables, one nullable timestamp column, and indexes. Existing rows are not updated or
deleted. The unique provider-message index is scoped to WhatsApp Cloud API records only.

Preview (no database connection): scripts\\migrate.ps1 upgrade 0003:0004 --sql
Apply only when approved:            scripts\\migrate.ps1 upgrade
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from app.core.config import get_settings
from app.db.migration_support import quote_identifier

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCHEMA = "lq"
IDENTITY = "whatsapp_identity"
EVENT = "whatsapp_webhook_event"
TOUCHPOINT_INDEX = "ux_touchpoint_whatsapp_cloud_message_id"


def upgrade() -> None:
    op.create_table(
        IDENTITY,
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column(
            "lead_id",
            sa.Uuid(),
            sa.ForeignKey(f"{SCHEMA}.lead.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("business_account_id", sa.Text(), nullable=False),
        sa.Column("whatsapp_user_id", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "last_seen_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.UniqueConstraint(
            "business_account_id", "whatsapp_user_id", name="uq_whatsapp_identity_account_user"
        ),
        schema=SCHEMA,
    )
    op.create_index("ix_whatsapp_identity_lead", IDENTITY, ["lead_id"], schema=SCHEMA)

    op.create_table(
        EVENT,
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("business_account_id", sa.Text(), nullable=False),
        sa.Column("phone_number_id", sa.Text(), nullable=False),
        sa.Column("event_key", sa.Text(), nullable=False),
        sa.Column("event_type", sa.Text(), nullable=False),
        sa.Column("provider_message_id", sa.Text(), nullable=False),
        sa.Column("whatsapp_user_id", sa.Text(), nullable=True),
        sa.Column(
            "lead_id",
            sa.Uuid(),
            sa.ForeignKey(f"{SCHEMA}.lead.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "message_id",
            sa.BigInteger(),
            sa.ForeignKey(f"{SCHEMA}.message.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "touchpoint_id",
            sa.BigInteger(),
            sa.ForeignKey(f"{SCHEMA}.touchpoint.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "payload",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "processing_status", sa.Text(), nullable=False, server_default=sa.text("'received'")
        ),
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column(
            "received_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.UniqueConstraint(
            "business_account_id", "event_key", name="uq_whatsapp_webhook_event_account_key"
        ),
        sa.CheckConstraint(
            "event_type IN ('incoming_message','message_status')",
            name="whatsapp_webhook_event_type_check",
        ),
        sa.CheckConstraint(
            "processing_status IN ('received','processing','retry','processed','failed')",
            name="whatsapp_webhook_event_processing_status_check",
        ),
        sa.CheckConstraint("attempt_count >= 0", name="whatsapp_webhook_event_attempt_count_check"),
        schema=SCHEMA,
    )
    op.create_index(
        "ix_whatsapp_webhook_event_queue",
        EVENT,
        ["processing_status", "next_attempt_at", "received_at"],
        schema=SCHEMA,
    )
    op.create_index(
        "ix_whatsapp_webhook_event_provider_message",
        EVENT,
        ["business_account_id", "provider_message_id"],
        schema=SCHEMA,
    )

    op.add_column(
        "touchpoint",
        sa.Column("failed_at", sa.DateTime(timezone=True), nullable=True),
        schema=SCHEMA,
    )
    op.create_index(
        TOUCHPOINT_INDEX,
        "touchpoint",
        ["provider_message_id"],
        unique=True,
        schema=SCHEMA,
        postgresql_where=sa.text("provider = 'whatsapp_cloud' AND provider_message_id IS NOT NULL"),
    )

    app_role = quote_identifier(get_settings().db_user)
    for table in (IDENTITY, EVENT):
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE {SCHEMA}.{table} TO {app_role}")


def downgrade() -> None:
    op.drop_index(TOUCHPOINT_INDEX, table_name="touchpoint", schema=SCHEMA)
    op.drop_column("touchpoint", "failed_at", schema=SCHEMA)
    op.drop_table(EVENT, schema=SCHEMA)
    op.drop_table(IDENTITY, schema=SCHEMA)
