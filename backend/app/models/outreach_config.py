"""Outreach setup: message templates, cadences (contact sequences) and campaigns."""

from __future__ import annotations

import uuid
from datetime import datetime, time
from decimal import Decimal
from typing import Any

from sqlalchemy import ForeignKey, Numeric, Text, text
from sqlalchemy.dialects.postgresql import (
    ARRAY,  # text[] columns: supports @>, &&, ANY
    JSONB,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, created_at, identity_pk


class MessageTemplate(Base):
    """Approved message text per channel and language (WhatsApp, SMS DLT, email, voice script)."""

    __tablename__ = "message_template"

    id: Mapped[int] = identity_pk()
    code: Mapped[str]  # e.g. reconnect_d0
    channel: Mapped[str]  # OutboundChannel
    language: Mapped[str] = mapped_column(server_default=text("'en'"))
    subject: Mapped[str | None]  # email only
    body: Mapped[str]  # with {{first_name}} style variables
    variables: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default=text("'{}'::text[]"))
    provider_template_name: Mapped[str | None]  # WhatsApp template name at the provider
    dlt_template_id: Mapped[str | None]  # SMS DLT template id
    approval_status: Mapped[str] = mapped_column(server_default=text("'draft'"))  # ApprovalStatus
    is_active: Mapped[bool] = mapped_column(server_default=text("true"))
    created_at: Mapped[datetime] = created_at()


class Cadence(Base):
    """A contact sequence, e.g. the default 7-day WhatsApp / call / email / SMS sequence."""

    __tablename__ = "cadence"

    id: Mapped[int] = identity_pk()
    name: Mapped[str] = mapped_column(unique=True)
    description: Mapped[str | None]
    is_default: Mapped[bool] = mapped_column(server_default=text("false"))
    is_active: Mapped[bool] = mapped_column(server_default=text("true"))
    created_at: Mapped[datetime] = created_at()

    steps: Mapped[list[CadenceStep]] = relationship(
        back_populates="cadence",
        order_by="CadenceStep.step_no",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class CadenceStep(Base):
    __tablename__ = "cadence_step"

    id: Mapped[int] = identity_pk()
    cadence_id: Mapped[int] = mapped_column(ForeignKey("lq.cadence.id", ondelete="CASCADE"))
    step_no: Mapped[int]
    day_offset: Mapped[int]  # days after enrolment
    channel: Mapped[str]  # OutboundChannel
    template_code: Mapped[str]
    window_start: Mapped[time] = mapped_column(server_default=text("'10:00'"))
    window_end: Mapped[time] = mapped_column(server_default=text("'19:00'"))
    max_attempts: Mapped[int] = mapped_column(server_default=text("1"))
    retry_gap_minutes: Mapped[int] = mapped_column(server_default=text("240"))
    condition: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))

    cadence: Mapped[Cadence] = relationship(back_populates="steps")


class Campaign(Base):
    """A batch of leads worked with one cadence (can be a pilot with a control group)."""

    __tablename__ = "campaign"

    id: Mapped[int] = identity_pk()
    name: Mapped[str] = mapped_column(unique=True)
    description: Mapped[str | None]
    cadence_id: Mapped[int] = mapped_column(ForeignKey("lq.cadence.id"))
    segment_filter: Mapped[dict[str, Any]] = mapped_column(
        JSONB, server_default=text("'{}'::jsonb")
    )
    is_pilot: Mapped[bool] = mapped_column(server_default=text("false"))
    control_group_pct: Mapped[Decimal] = mapped_column(Numeric(5, 2), server_default=text("0"))
    daily_lead_limit: Mapped[int | None]
    status: Mapped[str] = mapped_column(server_default=text("'draft'"))  # CampaignStatus
    starts_at: Mapped[datetime | None]
    ends_at: Mapped[datetime | None]
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("lq.staff_user.id"))
    created_at: Mapped[datetime] = created_at()

    cadence: Mapped[Cadence] = relationship()
