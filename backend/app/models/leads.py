"""Leads and what is known about them before outreach."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from sqlalchemy import ForeignKey, Numeric, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, created_at, identity_pk, updated_at, uuid_pk
from app.db.types import CIText

if TYPE_CHECKING:
    from app.models.outreach import Conversation
    from app.models.people import StaffUser
    from app.models.programmes import Intake, Programme
    from app.models.qualification import EligibilityResult, QualificationAnswer, ScoreHistory
    from app.models.whatsapp import WhatsAppIdentity
    from app.models.workflow import Assignment


class Lead(Base):
    __tablename__ = "lead"

    id: Mapped[uuid.UUID] = uuid_pk()
    crm_lead_id: Mapped[str | None] = mapped_column(unique=True)  # id in client CRM / import
    full_name: Mapped[str | None]
    first_name: Mapped[str | None]
    email: Mapped[str | None] = mapped_column(CIText())
    phone_e164: Mapped[str | None]  # +919876543210
    alt_phone_e164: Mapped[str | None]
    city: Mapped[str | None]
    state: Mapped[str | None]
    preferred_language: Mapped[str | None]

    # What was known before outreach (from the CRM)
    lead_source: Mapped[str | None]
    source_campaign: Mapped[str | None]
    enquiry_date: Mapped[date | None]
    course_enquired: Mapped[str | None]
    programme_code: Mapped[str | None] = mapped_column(ForeignKey("lq.programme.code"))

    # Lifecycle
    status: Mapped[str] = mapped_column(server_default=text("'new'"))  # LeadStatus
    exclusion_reason: Mapped[str | None]
    close_reason: Mapped[str | None]
    do_not_contact: Mapped[bool] = mapped_column(server_default=text("false"))
    merged_into_lead_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("lq.lead.id"))

    # Outreach priority (before contact) and qualification (after contact)
    outreach_priority: Mapped[int | None]
    outreach_priority_breakdown: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    current_score: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    current_tier: Mapped[str | None]  # LeadTier
    target_intake_id: Mapped[int | None] = mapped_column(ForeignKey("lq.intake.id"))
    assigned_to: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("lq.staff_user.id"))
    campaign_id: Mapped[int | None] = mapped_column(ForeignKey("lq.campaign.id"))
    is_control_group: Mapped[bool] = mapped_column(server_default=text("false"))

    # Activity timestamps (queue ordering, silence rules)
    last_inbound_at: Mapped[datetime | None]
    last_outbound_at: Mapped[datetime | None]
    last_two_way_at: Mapped[datetime | None]
    next_action_at: Mapped[datetime | None]
    ai_summary: Mapped[str | None]
    raw_import: Mapped[dict[str, Any] | None] = mapped_column(JSONB)  # original CRM row
    created_at: Mapped[datetime] = created_at()
    updated_at: Mapped[datetime] = updated_at()

    # --- Related records ---
    programme: Mapped[Programme | None] = relationship()
    target_intake: Mapped[Intake | None] = relationship()
    assigned_staff: Mapped[StaffUser | None] = relationship(foreign_keys=[assigned_to])

    source_records: Mapped[list[LeadSourceRecord]] = relationship(
        back_populates="lead", cascade="all, delete-orphan", passive_deletes=True
    )
    contact_check: Mapped[LeadContactCheck | None] = relationship(
        back_populates="lead", cascade="all, delete-orphan", passive_deletes=True
    )
    consents: Mapped[list[ConsentRecord]] = relationship(
        back_populates="lead",
        order_by="ConsentRecord.recorded_at",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    crm_history: Mapped[list[CrmHistory]] = relationship(
        back_populates="lead",
        order_by="CrmHistory.occurred_at",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    answers: Mapped[list[QualificationAnswer]] = relationship(
        back_populates="lead", cascade="all, delete-orphan", passive_deletes=True
    )
    eligibility_results: Mapped[list[EligibilityResult]] = relationship(
        back_populates="lead", cascade="all, delete-orphan", passive_deletes=True
    )
    score_history: Mapped[list[ScoreHistory]] = relationship(
        back_populates="lead",
        order_by="ScoreHistory.created_at",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    conversations: Mapped[list[Conversation]] = relationship(
        back_populates="lead", cascade="all, delete-orphan", passive_deletes=True
    )
    whatsapp_identities: Mapped[list[WhatsAppIdentity]] = relationship(
        back_populates="lead",
        order_by="WhatsAppIdentity.created_at",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    assignments: Mapped[list[Assignment]] = relationship(
        back_populates="lead", cascade="all, delete-orphan", passive_deletes=True
    )


class LeadSourceRecord(Base):
    """Every original CRM record behind a lead (history kept when duplicates are merged)."""

    __tablename__ = "lead_source_record"

    id: Mapped[int] = identity_pk()
    lead_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("lq.lead.id", ondelete="CASCADE"))
    crm_lead_id: Mapped[str | None]
    lead_source: Mapped[str | None]
    source_campaign: Mapped[str | None]
    enquiry_date: Mapped[date | None]
    course_enquired: Mapped[str | None]
    raw: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    imported_at: Mapped[datetime] = created_at()
    import_batch_id: Mapped[int | None] = mapped_column(
        ForeignKey("lq.import_batch.id", ondelete="SET NULL")
    )  # migration 0003

    lead: Mapped[Lead] = relationship(back_populates="source_records")


class LeadContactCheck(Base):
    """Result of data-cleaning checks on the lead's phone and email."""

    __tablename__ = "lead_contact_check"

    lead_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("lq.lead.id", ondelete="CASCADE"), primary_key=True
    )
    phone_valid: Mapped[bool | None]
    phone_line_type: Mapped[str | None]
    phone_active: Mapped[bool | None]
    whatsapp_available: Mapped[bool | None]
    email_valid: Mapped[bool | None]
    dnd_registered: Mapped[bool | None]
    checked_at: Mapped[datetime] = created_at()
    details: Mapped[dict[str, Any] | None] = mapped_column(JSONB)

    lead: Mapped[Lead] = relationship(back_populates="contact_check")


class ConsentRecord(Base):
    """Consent granted or withdrawn per channel, with evidence (DPDP Act / TRAI / WhatsApp)."""

    __tablename__ = "consent_record"

    id: Mapped[int] = identity_pk()
    lead_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("lq.lead.id", ondelete="CASCADE"))
    channel: Mapped[str]  # ConsentChannel
    purpose: Mapped[str] = mapped_column(server_default=text("'admissions_counselling'"))
    status: Mapped[str]  # ConsentStatus
    source: Mapped[str]  # enquiry_form, whatsapp_optin, verbal_on_call, stop_keyword ...
    evidence: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    recorded_at: Mapped[datetime] = created_at()

    lead: Mapped[Lead] = relationship(back_populates="consents")


class SuppressionEntry(Base):
    """A phone number or email that must never be contacted."""

    __tablename__ = "suppression_list"

    id: Mapped[int] = identity_pk()
    phone_e164: Mapped[str | None]
    email: Mapped[str | None] = mapped_column(CIText())
    reason: Mapped[str]  # opted_out, complaint, wrong_number, legal
    created_at: Mapped[datetime] = created_at()


class CrmHistory(Base):
    """Past call dispositions and counsellor notes imported from the CRM."""

    __tablename__ = "crm_history"

    id: Mapped[int] = identity_pk()
    lead_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("lq.lead.id", ondelete="CASCADE"))
    occurred_at: Mapped[datetime | None]
    disposition: Mapped[str | None]
    counsellor_name: Mapped[str | None]
    notes: Mapped[str | None]
    extracted: Mapped[dict[str, Any] | None] = mapped_column(JSONB)  # what the AI read
    raw: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    import_batch_id: Mapped[int | None] = mapped_column(
        ForeignKey("lq.import_batch.id", ondelete="SET NULL")
    )  # migration 0003

    lead: Mapped[Lead] = relationship(back_populates="crm_history")


class ImportBatch(Base):
    """One uploaded file (leads or CRM history) with its column mapping and report (0003)."""

    __tablename__ = "import_batch"

    id: Mapped[int] = identity_pk()
    kind: Mapped[str]  # ImportKind
    file_name: Mapped[str]
    checksum: Mapped[str]  # sha256 of the file
    column_map: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    status: Mapped[str] = mapped_column(server_default=text("'previewed'"))  # ImportStatus
    total_rows: Mapped[int] = mapped_column(server_default=text("0"))
    imported_rows: Mapped[int] = mapped_column(server_default=text("0"))
    rejected_rows: Mapped[int] = mapped_column(server_default=text("0"))
    report: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    uploaded_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("lq.staff_user.id"))
    created_at: Mapped[datetime] = created_at()
