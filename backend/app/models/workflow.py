"""Counsellor workflow: assignments, call outcomes (dispositions) and booked callbacks."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, created_at, identity_pk

if TYPE_CHECKING:
    from app.models.leads import Lead
    from app.models.people import StaffUser


class Assignment(Base):
    """Which counsellor owns a lead. Only one active assignment per lead (database rule)."""

    __tablename__ = "assignment"

    id: Mapped[int] = identity_pk()
    lead_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("lq.lead.id", ondelete="CASCADE"))
    staff_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("lq.staff_user.id"))
    assigned_at: Mapped[datetime] = created_at()
    assignment_reason: Mapped[str | None]  # programme_match, language_match, load_balance ...
    tier_at_assignment: Mapped[str | None]
    sla_due_at: Mapped[datetime | None]
    first_contact_at: Mapped[datetime | None]
    status: Mapped[str] = mapped_column(server_default=text("'active'"))  # AssignmentStatus
    reassigned_from: Mapped[int | None] = mapped_column(ForeignKey("lq.assignment.id"))

    lead: Mapped[Lead] = relationship(back_populates="assignments")
    staff: Mapped[StaffUser] = relationship()


class Disposition(Base):
    """Outcome recorded by a counsellor after contact."""

    __tablename__ = "disposition"

    id: Mapped[int] = identity_pk()
    lead_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("lq.lead.id", ondelete="CASCADE"))
    staff_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("lq.staff_user.id"))
    disposition: Mapped[str]  # DispositionType
    notes: Mapped[str | None]
    revisit_on: Mapped[date | None]  # hands the lead back to AI nurture on this date
    score_feedback: Mapped[str | None]  # ScoreFeedback
    synced_to_crm_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = created_at()


class Callback(Base):
    """A callback the student asked for, at a specific time."""

    __tablename__ = "callback"

    id: Mapped[int] = identity_pk()
    lead_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("lq.lead.id", ondelete="CASCADE"))
    staff_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("lq.staff_user.id"))
    due_at: Mapped[datetime]
    requested_via: Mapped[str | None]  # CallbackRequestedVia
    status: Mapped[str] = mapped_column(server_default=text("'pending'"))  # CallbackStatus
    created_by_agent: Mapped[bool] = mapped_column(server_default=text("true"))
    created_at: Mapped[datetime] = created_at()
