"""WhatsApp identity mappings and durable webhook inbox records (Step 21B)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import CheckConstraint, ForeignKey, Index, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, identity_pk
from app.db.base import created_at as timestamp_default

if TYPE_CHECKING:
    from app.models.leads import Lead


class WhatsAppIdentity(Base):
    """A Meta business-scoped WhatsApp user ID associated with one LQA lead."""

    __tablename__ = "whatsapp_identity"

    id: Mapped[int] = identity_pk()
    lead_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("lq.lead.id", ondelete="CASCADE"))
    business_account_id: Mapped[str]
    whatsapp_user_id: Mapped[str]
    created_at: Mapped[datetime] = timestamp_default()
    last_seen_at: Mapped[datetime] = timestamp_default()

    lead: Mapped[Lead] = relationship(back_populates="whatsapp_identities")

    __table_args__ = (
        UniqueConstraint(
            "business_account_id", "whatsapp_user_id", name="uq_whatsapp_identity_account_user"
        ),
        Index("ix_whatsapp_identity_lead", "lead_id"),
    )


class WhatsAppWebhookEvent(Base):
    """A deduplicated, retryable inbox record for one inbound event or status update."""

    __tablename__ = "whatsapp_webhook_event"

    id: Mapped[int] = identity_pk()
    business_account_id: Mapped[str]
    phone_number_id: Mapped[str]
    event_key: Mapped[str]
    event_type: Mapped[str]
    provider_message_id: Mapped[str]
    whatsapp_user_id: Mapped[str | None]
    lead_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("lq.lead.id", ondelete="SET NULL"))
    message_id: Mapped[int | None] = mapped_column(ForeignKey("lq.message.id", ondelete="SET NULL"))
    touchpoint_id: Mapped[int | None] = mapped_column(
        ForeignKey("lq.touchpoint.id", ondelete="SET NULL")
    )
    payload: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    processing_status: Mapped[str] = mapped_column(
        nullable=False, server_default=text("'received'")
    )
    attempt_count: Mapped[int] = mapped_column(nullable=False, server_default=text("0"))
    received_at: Mapped[datetime] = timestamp_default()
    processed_at: Mapped[datetime | None]
    next_attempt_at: Mapped[datetime | None]
    locked_until: Mapped[datetime | None]
    last_error: Mapped[str | None]

    lead: Mapped[Lead | None] = relationship()

    __table_args__ = (
        UniqueConstraint(
            "business_account_id", "event_key", name="uq_whatsapp_webhook_event_account_key"
        ),
        CheckConstraint(
            "event_type IN ('incoming_message','message_status')",
            name="whatsapp_webhook_event_type_check",
        ),
        CheckConstraint(
            "processing_status IN ('received','processing','retry','processed','failed')",
            name="whatsapp_webhook_event_processing_status_check",
        ),
        CheckConstraint("attempt_count >= 0", name="whatsapp_webhook_event_attempt_count_check"),
        Index(
            "ix_whatsapp_webhook_event_queue",
            "processing_status",
            "next_attempt_at",
            "received_at",
        ),
        Index(
            "ix_whatsapp_webhook_event_provider_message",
            "business_account_id",
            "provider_message_id",
        ),
    )
