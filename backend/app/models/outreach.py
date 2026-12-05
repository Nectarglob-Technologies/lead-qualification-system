"""Outreach activity: campaign enrolments, conversations, touchpoints, messages and calls."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from sqlalchemy import ForeignKey, Index, Numeric, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, created_at, identity_pk

if TYPE_CHECKING:
    from app.models.leads import Lead


class CampaignEnrollment(Base):
    """Where a lead is in a campaign's cadence."""

    __tablename__ = "campaign_enrollment"

    id: Mapped[int] = identity_pk()
    campaign_id: Mapped[int] = mapped_column(ForeignKey("lq.campaign.id", ondelete="CASCADE"))
    lead_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("lq.lead.id", ondelete="CASCADE"))
    cadence_id: Mapped[int] = mapped_column(ForeignKey("lq.cadence.id"))
    current_step: Mapped[int] = mapped_column(server_default=text("0"))
    status: Mapped[str] = mapped_column(server_default=text("'active'"))  # EnrollmentStatus
    stop_reason: Mapped[str | None]  # replied, opted_out, wrong_contact, assigned
    enrolled_at: Mapped[datetime] = created_at()
    next_step_at: Mapped[datetime | None]
    completed_at: Mapped[datetime | None]


class Conversation(Base):
    """One thread per lead per channel."""

    __tablename__ = "conversation"

    id: Mapped[int] = identity_pk()
    lead_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("lq.lead.id", ondelete="CASCADE"))
    channel: Mapped[str]  # ConversationChannel
    status: Mapped[str] = mapped_column(server_default=text("'open'"))  # ConversationStatus
    agent_state: Mapped[dict[str, Any]] = mapped_column(
        JSONB, server_default=text("'{}'::jsonb")
    )  # conversation-agent state (next question, pending items)
    service_window_ends_at: Mapped[datetime | None]  # WhatsApp 24-hour window
    started_at: Mapped[datetime] = created_at()
    last_message_at: Mapped[datetime | None]

    lead: Mapped[Lead] = relationship(back_populates="conversations")
    messages: Mapped[list[Message]] = relationship(
        back_populates="conversation",
        order_by="Message.created_at",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class Touchpoint(Base):
    """Every outbound attempt and inbound event, on any channel (messages and calls)."""

    __tablename__ = "touchpoint"

    id: Mapped[int] = identity_pk()
    lead_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("lq.lead.id", ondelete="CASCADE"))
    enrollment_id: Mapped[int | None] = mapped_column(
        ForeignKey("lq.campaign_enrollment.id", ondelete="SET NULL")
    )
    cadence_step_id: Mapped[int | None] = mapped_column(ForeignKey("lq.cadence_step.id"))
    channel: Mapped[str]  # ConversationChannel
    direction: Mapped[str]  # Direction
    template_id: Mapped[int | None] = mapped_column(ForeignKey("lq.message_template.id"))
    provider: Mapped[str | None]  # gupshup, exotel, msg91, acs ...
    provider_message_id: Mapped[str | None]
    status: Mapped[str] = mapped_column(server_default=text("'queued'"))  # TouchpointStatus
    error: Mapped[str | None]
    attempt_no: Mapped[int] = mapped_column(server_default=text("1"))
    scheduled_at: Mapped[datetime | None]
    sent_at: Mapped[datetime | None]
    delivered_at: Mapped[datetime | None]
    read_at: Mapped[datetime | None]
    failed_at: Mapped[datetime | None]
    claimed_at: Mapped[datetime | None]  # migration 0005: when a worker marked it 'sending'
    cost_inr: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))
    created_at: Mapped[datetime] = created_at()

    __table_args__ = (
        Index(
            "ux_touchpoint_whatsapp_cloud_message_id",
            "provider_message_id",
            unique=True,
            postgresql_where=text(
                "provider = 'whatsapp_cloud' AND provider_message_id IS NOT NULL"
            ),
        ),
        Index("ix_touchpoint_sending", "claimed_at", postgresql_where=text("status = 'sending'")),
    )

    call_record: Mapped[CallRecord | None] = relationship(
        back_populates="touchpoint", cascade="all, delete-orphan", passive_deletes=True
    )


class Message(Base):
    __tablename__ = "message"

    id: Mapped[int] = identity_pk()
    conversation_id: Mapped[int] = mapped_column(
        ForeignKey("lq.conversation.id", ondelete="CASCADE")
    )
    lead_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("lq.lead.id", ondelete="CASCADE"))
    touchpoint_id: Mapped[int | None] = mapped_column(
        ForeignKey("lq.touchpoint.id", ondelete="SET NULL")
    )
    direction: Mapped[str]  # Direction
    sender: Mapped[str]  # MessageSender
    content_type: Mapped[str] = mapped_column(server_default=text("'text'"))  # ContentType
    content: Mapped[str | None]
    payload: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    language: Mapped[str | None]
    created_at: Mapped[datetime] = created_at()

    conversation: Mapped[Conversation] = relationship(back_populates="messages")


class CallRecord(Base):
    __tablename__ = "call_record"

    id: Mapped[int] = identity_pk()
    touchpoint_id: Mapped[int] = mapped_column(
        ForeignKey("lq.touchpoint.id", ondelete="CASCADE"), unique=True
    )
    lead_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("lq.lead.id", ondelete="CASCADE"))
    provider_call_id: Mapped[str | None]
    from_number: Mapped[str | None]
    to_number: Mapped[str | None]
    started_at: Mapped[datetime | None]
    answered_at: Mapped[datetime | None]
    ended_at: Mapped[datetime | None]
    duration_sec: Mapped[int | None]
    outcome: Mapped[str | None]  # CallOutcome
    transferred_to: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("lq.staff_user.id"))
    recording_url: Mapped[str | None]
    transcript: Mapped[str | None]
    transcript_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    cost_inr: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))

    touchpoint: Mapped[Touchpoint] = relationship(back_populates="call_record")
