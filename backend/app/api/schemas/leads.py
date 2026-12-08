"""Lead import, lead list and suppression list: requests and responses (Steps 11-14)."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.api.schemas.common import ApiModel, Money


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


# --- imports ------------------------------------------------------------------------------
class ImportRowOut(BaseModel):
    line: int = Field(description="Line in the file (header = 1)")
    outcome: str = Field(
        description="ok (preview), created, updated, unchanged (already imported) or rejected"
    )
    crm_lead_id: str | None = None
    lead_id: str | None = None
    warnings: list[str] = []
    reason: str | None = None


class ImportReportOut(BaseModel):
    batch_id: int | None
    kind: str
    dry_run: bool
    file_name: str
    total_rows: int
    imported: int
    created: int
    updated: int
    rejected: int
    with_warnings: int
    mapping: dict[str, str | None] = Field(description="file column -> lead field (null = ignored)")
    mapping_problems: list[str]
    unmapped_columns: list[str]
    file_warnings: list[str]
    already_imported_batch: int | None
    rows: list[ImportRowOut]
    preview: list[dict[str, Any]] = Field(description="First rows as they will be saved")
    processing: dict[str, Any] = Field(
        description="After a real import: kept / merged / excluded per lead, with reasons"
    )


class ImportBatchSummary(ApiModel):
    id: int
    kind: str
    file_name: str
    status: str
    total_rows: int
    imported_rows: int
    rejected_rows: int
    uploaded_by: uuid.UUID | None
    created_at: datetime


class ImportBatchOut(ImportBatchSummary):
    column_map: dict[str, Any]
    report: dict[str, Any]


# --- leads --------------------------------------------------------------------------------
class LeadSummary(ApiModel):
    id: uuid.UUID
    crm_lead_id: str | None
    full_name: str | None
    phone_e164: str | None
    email: str | None
    city: str | None
    lead_source: str | None
    enquiry_date: date | None
    course_enquired: str | None
    programme_code: str | None
    status: str
    exclusion_reason: str | None
    merged_into_lead_id: uuid.UUID | None
    outreach_priority: int | None
    current_score: Money | None = None  # Step 20
    current_tier: str | None = None
    created_at: datetime


class ContactCheckOut(ApiModel):
    phone_valid: bool | None
    phone_line_type: str | None
    phone_active: bool | None
    whatsapp_available: bool | None
    email_valid: bool | None
    dnd_registered: bool | None
    checked_at: datetime
    details: dict[str, Any] | None


class ConsentOut(ApiModel):
    id: int
    channel: str
    purpose: str
    status: str
    source: str
    evidence: dict[str, Any] | None
    recorded_at: datetime


class SourceRecordOut(ApiModel):
    id: int
    crm_lead_id: str | None
    lead_source: str | None
    source_campaign: str | None
    enquiry_date: date | None
    course_enquired: str | None
    import_batch_id: int | None
    imported_at: datetime


class CrmHistoryOut(ApiModel):
    id: int
    occurred_at: datetime | None
    disposition: str | None
    counsellor_name: str | None
    notes: str | None
    extracted: dict[str, Any] | None
    import_batch_id: int | None


class AnswerOut(BaseModel):
    data_point: str
    answer: str | None
    value_text: str | None
    value_number: Money | None
    confidence: Money | None
    source: str


class LeadDetail(LeadSummary):
    first_name: str | None
    alt_phone_e164: str | None
    state: str | None
    preferred_language: str | None
    source_campaign: str | None
    do_not_contact: bool
    next_action_at: datetime | None
    outreach_priority_breakdown: dict[str, Any] | None
    contact_check: ContactCheckOut | None
    consents: list[ConsentOut]
    source_records: list[SourceRecordOut]
    crm_history: list[CrmHistoryOut]
    known_answers: list[AnswerOut] = Field(
        default_factory=list, description="Current answers, e.g. pre-filled from CRM notes"
    )
    suppression_reasons: list[str] = Field(
        default_factory=list, description="Why the lead's phone or email is on the list"
    )
    start_requested: bool = Field(
        default=False, description="The student sent START but an admin must lift the opt-out"
    )


class ProcessIn(_In):
    lead_ids: list[uuid.UUID] | None = Field(
        default=None, max_length=20000, description="Empty = every lead that is new or ready"
    )
    use_ai: bool = Field(default=True, description="Let the AI read notes / match courses")


class ProcessOut(BaseModel):
    leads: int
    counts: dict[str, int]
    ai_notes_read: int
    ai_errors: int
    outcomes: dict[str, dict[str, Any]]


class MergeIn(_In):
    into_lead_id: uuid.UUID = Field(description="The lead to keep")


class NotDuplicateIn(_In):
    other_lead_id: uuid.UUID


class PossibleDuplicateOut(BaseModel):
    lead: LeadSummary
    similar: list[LeadSummary]


class ConsentIn(_In):
    channel: Literal["voice", "whatsapp", "sms", "email", "all"]
    status: Literal["granted", "withdrawn"]
    source: str = Field(default="counsellor", min_length=2, max_length=50)
    note: str | None = Field(default=None, max_length=500)


class LiftOptOutIn(_In):
    channels: Literal["whatsapp", "email", "all"]
    note: str = Field(
        min_length=10, max_length=500, description="Why contact is allowed again (audited)"
    )


class LiftOptOutOut(BaseModel):
    granted: list[str]
    suppression_removed: int
    reopened: bool
    lead: LeadDetail


class CommunicationMessageOut(BaseModel):
    id: int
    direction: str
    sender: str
    content_type: str
    content: str | None
    language: str | None
    created_at: datetime
    delivery_status: str | None
    sent_at: datetime | None
    delivered_at: datetime | None
    read_at: datetime | None
    failed_at: datetime | None
    delivery_error: str | None


class CommunicationConversationOut(BaseModel):
    id: int
    channel: str
    status: str
    started_at: datetime
    last_message_at: datetime | None
    service_window_ends_at: datetime | None
    messages: list[CommunicationMessageOut]


class LeadCommunicationsOut(BaseModel):
    lead_id: uuid.UUID
    conversations: list[CommunicationConversationOut]


# --- suppression list ---------------------------------------------------------------------
class SuppressionIn(_In):
    phone: str | None = Field(default=None, description="Any format; stored as +91...")
    email: str | None = None
    reason: Literal["opted_out", "complaint", "wrong_number", "legal"] = "opted_out"

    @model_validator(mode="after")
    def _one(self):
        if not (self.phone or self.email):
            raise ValueError("give a phone, an email or both")
        return self


class SuppressionOut(ApiModel):
    id: int
    phone_e164: str | None
    email: str | None
    reason: str
    created_at: datetime
