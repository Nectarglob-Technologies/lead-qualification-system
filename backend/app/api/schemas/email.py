"""Email Phase A (Outlook): sending an invitation, and the email set-up state."""

from __future__ import annotations

from datetime import datetime

from pydantic import Field, field_validator

from app.api.schemas.common import ApiModel


class EmailInvitationIn(ApiModel):
    template_code: str = Field(min_length=1, max_length=100, examples=["mba_invite"])

    @field_validator("template_code")
    @classmethod
    def _code(cls, value: str) -> str:
        return value.strip().lower()


class EmailInvitationOut(ApiModel):
    touchpoint_id: int
    conversation_id: int
    status: str = Field(description="queued: the email worker sends it")
    subject: str
    to: str
    ref: str = Field(description="The lead's reference code (subject tag and WhatsApp text)")


class EmailStatusOut(ApiModel):
    enabled: bool
    live_send: bool
    problems: list[str] = Field(description="Empty = ready to send for real")
    folder: str = Field(description="The only mailbox folder that is read")
    last_check: datetime | None
    last_error: str | None
