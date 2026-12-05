"""WhatsApp messages that need a person (admins and managers).

GET  /api/v1/whatsapp/review              messages from numbers that matched no lead, or
                                          several (kept WHATSAPP_REVIEW_DAYS, never answered)
POST /api/v1/whatsapp/review/{id}/retry   process one again, e.g. after adding the number
                                          to the right lead (the worker picks it up)
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.api.deps import SessionDep, require_roles
from app.api.schemas.whatsapp import WhatsAppReviewOut
from app.models import StaffUser
from app.models.enums import StaffRole
from app.services import whatsapp_service as service
from app.services.changes import audit

router = APIRouter(prefix="/whatsapp", tags=["WhatsApp"])
Operator = Annotated[StaffUser, Depends(require_roles(StaffRole.ADMIN, StaffRole.MANAGER))]


def review_out(event) -> WhatsAppReviewOut:
    data = event.payload or {}
    problem, _, detail = (event.last_error or "").partition(": ")
    return WhatsAppReviewOut(
        id=event.id,
        received_at=event.received_at,
        from_number=data.get("from_number"),
        text=data.get("text"),
        message_type=data.get("message_type"),
        problem=problem or "queued_again",
        detail=detail,
        attempt_count=event.attempt_count,
    )


@router.get(
    "/review",
    response_model=list[WhatsAppReviewOut],
    summary="Messages from unknown numbers (not answered), newest first",
)
def review(
    session: SessionDep, _: Operator, limit: int = Query(100, ge=1, le=500)
) -> list[WhatsAppReviewOut]:
    return [review_out(e) for e in service.review_events(session, limit=limit)]


@router.post(
    "/review/{event_id}/retry",
    response_model=WhatsAppReviewOut,
    summary="Process an unmatched message again (after fixing the lead's number)",
)
def retry(event_id: int, session: SessionDep, operator: Operator) -> WhatsAppReviewOut:
    event = service.retry_event(session, event_id)
    audit(session, "whatsapp_webhook_event", event.id, "retry", operator)
    out = review_out(event)
    session.commit()
    return out
