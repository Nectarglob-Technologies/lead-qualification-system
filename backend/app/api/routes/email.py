"""Email for staff (admins and managers).

POST /api/v1/leads/{id}/email-invitation   queue an invitation email from an approved email
                                           template (every check runs now; the email
                                           worker sends it)
GET  /api/v1/email/status                  is email set up, and the last LQA folder check
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Request, status

from app.api.deps import SessionDep, require_roles
from app.api.schemas.email import EmailInvitationIn, EmailInvitationOut, EmailStatusOut
from app.models import StaffUser
from app.models.enums import StaffRole
from app.services import email_service as service

router = APIRouter(tags=["Email"])
Operator = Annotated[StaffUser, Depends(require_roles(StaffRole.ADMIN, StaffRole.MANAGER))]


@router.post(
    "/leads/{lead_id}/email-invitation",
    response_model=EmailInvitationOut,
    status_code=status.HTTP_201_CREATED,
    summary="Queue an invitation email (sent by the email worker)",
)
def send_invitation(
    lead_id: uuid.UUID,
    body: EmailInvitationIn,
    request: Request,
    session: SessionDep,
    operator: Operator,
) -> EmailInvitationOut:
    queued = service.queue_invitation(
        session, lead_id, body.template_code, settings=request.app.state.settings, actor=operator
    )
    email = queued.message.payload["email"]
    out = EmailInvitationOut(
        touchpoint_id=queued.touchpoint.id,
        conversation_id=queued.conversation.id,
        status=queued.touchpoint.status,
        subject=email["subject"],
        to=email["to"],
        ref=queued.message.payload["ref"],
    )
    session.commit()
    return out


@router.get("/email/status", response_model=EmailStatusOut, summary="Email set-up state")
def email_status(request: Request, session: SessionDep, _: Operator) -> EmailStatusOut:
    return EmailStatusOut(**service.status(session, request.app.state.settings))
