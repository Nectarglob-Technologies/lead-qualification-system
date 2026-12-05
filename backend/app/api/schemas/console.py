"""Test console (Step 18): requests and responses."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.api.schemas.common import ApiModel, Money
from app.api.schemas.conversations import (
    AnalysisOut,
    ConversationOut,
    MessageOut,
    StudentMessageIn,
)
from app.api.schemas.scoring import LeadScoreOut


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ConsoleLeadIn(_In):
    """A copy of a real lead (template_lead_id), or a blank test lead (full_name)."""

    template_lead_id: uuid.UUID | None = None
    full_name: str | None = Field(default=None, max_length=120)
    programme_code: str | None = Field(default=None, max_length=50)
    preferred_language: Literal["en", "hi"] | None = None
    copy_answers: bool = Field(
        default=False, description="copy the template's CRM-note answers (the agent confirms them)"
    )

    @model_validator(mode="after")
    def _template_or_name(self) -> ConsoleLeadIn:
        if self.template_lead_id is None and not (self.full_name or "").strip():
            raise ValueError("send template_lead_id, or full_name for a blank test lead")
        return self


class ConsoleMessageIn(StudentMessageIn):
    pass


class ConsoleLeadOut(ApiModel):
    id: uuid.UUID
    crm_lead_id: str | None
    full_name: str | None
    programme_code: str | None
    preferred_language: str | None
    status: str
    close_reason: str | None
    exclusion_reason: str | None
    created_at: datetime
    current_score: Money | None = None  # Step 20
    current_tier: str | None = None
    archived: bool = False
    stage: str | None = None
    conversation_id: int | None = None
    conversation_status: str | None = None


class AnswerRow(BaseModel):
    data_point: str
    label: str
    dimension: str
    required: bool
    option: str | None
    value: str | None
    value_text: str | None
    value_number: float | None
    source: str
    confirmed: bool
    confidence: float | None
    message_id: int | None
    captured_at: datetime


class MissingRow(BaseModel):
    data_point: str
    label: str


class EligibilityRow(BaseModel):
    programme_code: str
    programme_name: str | None
    is_lead_programme: bool
    status: str
    checked_by: str
    reasons: list[Any]
    checked_at: datetime


class ObjectionRow(BaseModel):
    kind: str | None
    phrase: str | None
    detected_by: str | None
    repeated: bool
    message_id: int | None
    at: datetime


class ConsentRow(BaseModel):
    channel: str
    status: str
    source: str
    at: datetime


class AiModeOut(BaseModel):
    provider: str
    ai_on: bool
    kb_answers: bool
    note: str


class ConsoleView(BaseModel):
    lead: ConsoleLeadOut
    conversation: ConversationOut | None
    state: dict[str, Any] = Field(description="the agent's memory: stage, objections, notes...")
    handover: dict[str, Any] | None = Field(description="the handover request and its note")
    answers: list[AnswerRow]
    missing_required: list[MissingRow]
    eligibility: list[EligibilityRow]
    objections: list[ObjectionRow]
    consents: list[ConsentRow]
    start: dict[str, Any] = Field(description="how this copy was made (used by reset)")
    ai: AiModeOut
    analysis: AnalysisOut | None = Field(description="Step 19: the latest analysis, if any")
    analyses: int = Field(description="how many analyses this conversation has")
    scores: list[LeadScoreOut] = Field(
        default_factory=list, description="Step 20: score history, newest first (latest 20)"
    )


class ConsoleTurnOut(BaseModel):
    replies: list[MessageOut]
    detail: dict[str, Any]
    view: ConsoleView
