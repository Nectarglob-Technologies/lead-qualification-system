"""Counsellor work (Part 3): the queue, one lead's view, outcomes, manual assignment."""

from __future__ import annotations

import uuid
from datetime import date, datetime

from pydantic import Field, field_validator

from app.api.schemas.common import ApiModel


class MyLeadOut(ApiModel):
    assignment_id: int
    lead_id: uuid.UUID
    full_name: str | None
    phone: str | None
    email: str | None
    programme_code: str | None
    course_enquired: str | None
    tier: str | None
    score: float | None
    status: str
    counsellor: str
    assigned_at: datetime
    reason: str | None = Field(description="programme_match, language_match, load_balance, ...")
    sla_due_at: datetime | None = Field(description="Record a first outcome before this")
    first_contact_at: datetime | None
    overdue: bool
    next_callback_at: datetime | None
    summary: str | None
    unread: int = Field(default=0, description="Student WhatsApp messages not yet opened")


class AnswerLine(ApiModel):
    data_point: str
    label: str
    answer: str | None
    source: str
    captured_at: datetime | None


class MessageLine(ApiModel):
    id: int
    channel: str
    direction: str
    sender: str
    content: str | None
    created_at: datetime


class OutcomeLine(ApiModel):
    id: int
    disposition: str
    notes: str | None
    revisit_on: date | None
    staff_name: str | None
    created_at: datetime


class CallbackLine(ApiModel):
    id: int
    due_at: datetime
    status: str
    requested_via: str | None


class ChatOut(ApiModel):
    conversation_id: int | None
    mode: str = Field(description="ai, counsellor, or none (no open WhatsApp chat)")
    taken_by: str | None
    window_open: bool = Field(description="WhatsApp 24-hour window: free text allowed")
    window_ends_at: datetime | None
    handover_reason: str | None = Field(
        description="asked_for_person, finished, hot, turn_limit, callback_requested"
    )
    handover_label: str | None
    handover_note: str | None = Field(description="The AI's note for the counsellor")
    unread: int


class ReplyIn(ApiModel):
    text: str = Field(min_length=1, max_length=4000)


class ReplyOut(ApiModel):
    message_id: int
    touchpoint_id: int | None
    chat: ChatOut


class CountsOut(ApiModel):
    open: int
    not_contacted: int
    overdue: int
    unread: int = Field(description="Leads with unread student messages")


class MyLeadDetailOut(ApiModel):
    lead_id: uuid.UUID
    full_name: str | None
    phone: str | None
    email: str | None
    city: str | None
    programme_code: str | None
    course_enquired: str | None
    status: str
    tier: str | None
    score: float | None
    score_reason: str | None
    summary: str | None = Field(description="The AI's summary of the conversation")
    next_best_action: str | None
    assigned_to: str | None
    sla_due_at: datetime | None
    answers: list[AnswerLine]
    messages: list[MessageLine]
    outcomes: list[OutcomeLine]
    callbacks: list[CallbackLine]
    chat: ChatOut


class OutcomeIn(ApiModel):
    disposition: str = Field(examples=["connected", "call_back_later", "enrolled"])
    notes: str | None = Field(default=None, max_length=4000)
    revisit_on: date | None = Field(default=None, description="Needed for revisit_later")
    callback_at: datetime | None = Field(default=None, description="Needed for call_back_later")
    score_feedback: str | None = Field(default=None, pattern="^(too_high|too_low|correct)$")

    @field_validator("disposition")
    @classmethod
    def _code(cls, value: str) -> str:
        return value.strip().lower()


class OutcomeOut(ApiModel):
    id: int
    disposition: str
    lead_status: str
    assignment_open: bool


class AssignIn(ApiModel):
    staff_id: uuid.UUID


class AssignmentOut(ApiModel):
    id: int
    lead_id: uuid.UUID
    staff_id: uuid.UUID
    reason: str | None
    sla_due_at: datetime | None


class CounsellorOut(ApiModel):
    id: uuid.UUID
    full_name: str
    languages: list[str]
    programme_codes: list[str]
    max_open_leads: int
    open_leads: int
    is_available: bool
