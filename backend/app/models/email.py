"""Email Phase A records (migration 0006): email events and the mailbox check position."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import CheckConstraint, ForeignKey, Index, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, identity_pk
from app.db.base import created_at as timestamp_default

EMAIL_EVENT_KINDS = ("click", "open", "bounce", "reply", "unsubscribe")


class EmailEvent(Base):
    """One click / open / bounce / reply / unsubscribe; event_key makes each one count once."""

    __tablename__ = "email_event"

    id: Mapped[int] = identity_pk()
    event_key: Mapped[str]
    kind: Mapped[str]
    lead_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("lq.lead.id", ondelete="CASCADE"))
    touchpoint_id: Mapped[int | None] = mapped_column(
        ForeignKey("lq.touchpoint.id", ondelete="SET NULL")
    )
    message_id: Mapped[int | None] = mapped_column(ForeignKey("lq.message.id", ondelete="SET NULL"))
    provider_message_id: Mapped[str | None]
    counted: Mapped[bool] = mapped_column(server_default=text("true"))
    detail: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    occurred_at: Mapped[datetime]
    created_at: Mapped[datetime] = timestamp_default()

    __table_args__ = (
        UniqueConstraint("event_key", name="uq_email_event_key"),
        CheckConstraint(
            "kind IN ('click','open','bounce','reply','unsubscribe')",
            name="email_event_kind_check",
        ),
        Index("ix_email_event_lead", "lead_id", "kind", "occurred_at"),
    )


class MailboxSync(Base):
    """Where the last check of one mailbox folder stopped (Microsoft Graph delta link)."""

    __tablename__ = "mailbox_sync"

    mailbox: Mapped[str] = mapped_column(primary_key=True)
    folder: Mapped[str] = mapped_column(primary_key=True)
    folder_id: Mapped[str | None]
    delta_link: Mapped[str | None]
    last_synced_at: Mapped[datetime | None]
    last_error: Mapped[str | None]
