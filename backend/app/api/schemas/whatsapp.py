"""WhatsApp review list (messages from numbers that matched no lead, or several)."""

from __future__ import annotations

from datetime import datetime

from pydantic import Field

from app.api.schemas.common import ApiModel


class WhatsAppReviewOut(ApiModel):
    id: int
    received_at: datetime
    from_number: str | None = Field(None, description="None once removed (after the review days)")
    text: str | None = Field(None, description="None once removed (after the review days)")
    message_type: str | None = None
    problem: str = Field(
        description="unknown_sender, ambiguous_sender, or queued_again (after a retry)"
    )
    detail: str
    attempt_count: int
