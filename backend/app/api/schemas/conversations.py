"""Conversations with the agent: requests and responses (Step 17a)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.api.schemas.common import ApiModel

Channel = Literal["webchat", "whatsapp", "sms", "email", "voice"]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ConversationStartIn(_In):
    lead_id: uuid.UUID
    channel: Channel = Field(
        default="webchat", description="webchat for testing; real channels arrive in Step 23"
    )
    template_code: str | None = Field(
        default=None,
        min_length=1,
        max_length=100,
        description="Required for WhatsApp starts: active Meta-approved template code",
    )


class StudentMessageIn(_In):
    """What the student says: typed text, or the text of the quick-reply button tapped."""

    text: str | None = Field(default=None, max_length=2000, examples=["B.Com 2019, around 64%"])
    quick_reply: str | None = Field(default=None, max_length=200, examples=["EMI works"])

    @model_validator(mode="after")
    def _something_said(self) -> StudentMessageIn:
        if not (self.text or "").strip() and not (self.quick_reply or "").strip():
            raise ValueError("send text or quick_reply")
        return self


class MessageOut(ApiModel):
    id: int
    direction: str
    sender: str
    content_type: str
    content: str | None
    quick_replies: list[str] = []
    sources: list[dict[str, Any]] = Field(
        default=[], description="agent replies: knowledge-base passages the answer came from"
    )
    language: str | None
    created_at: datetime
    understood: dict[str, Any] | None = Field(
        default=None, description="student messages: what the agent read (answers, signal, AI)"
    )


class ConversationLeadOut(ApiModel):
    id: uuid.UUID
    full_name: str | None
    status: str
    close_reason: str | None
    programme_code: str | None
    do_not_contact: bool


class ConversationOut(ApiModel):
    id: int
    lead: ConversationLeadOut
    channel: str
    status: str
    started_at: datetime
    last_message_at: datetime | None
    state: dict[str, Any]
    messages: list[MessageOut]


class ConversationStartOut(ConversationOut):
    created: bool = Field(description="false = an open conversation already existed")


class TurnOut(ApiModel):
    conversation: ConversationOut
    replies: list[MessageOut]
    detail: dict[str, Any] = Field(
        description="signal, answers saved, AI use, eligibility, stage and actions taken"
    )


class AnalysisObjection(BaseModel):
    kind: str
    resolved: bool
    note: str | None = None
    by: str | None = Field(default=None, description="ai or rules")


class AnalysisOut(ApiModel):
    """Step 19: what a counsellor should know after a conversation."""

    id: int
    conversation_id: int | None
    created_at: datetime
    method: str = Field(description="ai or rules (AI off or failed)")
    trigger: str = Field(description="milestone (handover, done, closed) or manual")
    ai: str | None = Field(default=None, description="used, off, or failed: <reason>")
    model: str
    prompt: str | None = None
    summary: str | None
    sentiment: str | None
    objections: list[AnalysisObjection]
    next_best_action: str | None
    next_best_action_label: str | None = None
    key_facts: list[str] = []
    answers_saved: list[dict[str, Any]] = Field(
        default=[], description="missed answers filled from the conversation (with the quote)"
    )
    dropped: list[str] = Field(default=[], description="what the checks removed, and why")
    cost_inr: float | None = None
