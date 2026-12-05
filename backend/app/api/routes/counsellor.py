"""Counsellor work (Part 3: roadmap steps 28 and 29).

GET  /api/v1/my-leads                     the queue, most urgent first. Counsellors see their
                                          own; managers and admins everyone's (?staff_id=)
GET  /api/v1/my-leads/{lead_id}           one lead: AI summary, answers, score, messages,
                                          outcomes, callbacks
POST /api/v1/leads/{lead_id}/outcomes     record what happened (the assigned counsellor,
                                          or a manager / admin)
POST /api/v1/leads/{lead_id}/assign       assign or move a lead (managers, admins)
GET  /api/v1/counsellors                  counsellors with their open leads (managers, admins)
GET  /api/v1/my-leads/counts              open / not contacted / overdue / unread (menu badge)
POST /api/v1/my-leads/{lead_id}/seen      the counsellor has read the chat
POST /api/v1/leads/{lead_id}/chat/take-over | hand-back | reply   (Part 4: AI <-> counsellor)
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy import select

from app.api.deps import CurrentUser, SessionDep, require_roles
from app.api.schemas.counsellor import (
    AnswerLine,
    AssignIn,
    AssignmentOut,
    CallbackLine,
    ChatOut,
    CounsellorOut,
    CountsOut,
    MessageLine,
    MyLeadDetailOut,
    MyLeadOut,
    OutcomeIn,
    OutcomeLine,
    OutcomeOut,
    ReplyIn,
    ReplyOut,
)
from app.models import (
    AiAnalysis,
    AnswerOption,
    Callback,
    Conversation,
    DataPoint,
    Disposition,
    Lead,
    Message,
    QualificationAnswer,
    ScoreHistory,
    StaffUser,
)
from app.models.enums import StaffRole
from app.services import handoff_service
from app.services import routing_service as service

router = APIRouter(tags=["Counsellor work"])
Manager = Annotated[StaffUser, Depends(require_roles(StaffRole.ADMIN, StaffRole.MANAGER))]


@router.get("/my-leads", response_model=list[MyLeadOut], summary="My leads, most urgent first")
def my_leads(
    session: SessionDep, user: CurrentUser, staff_id: uuid.UUID | None = None
) -> list[MyLeadOut]:
    return [MyLeadOut(**row) for row in service.my_leads(session, user, staff_id=staff_id)]


@router.get("/my-leads/counts", response_model=CountsOut, summary="Counts for the menu badge")
def my_lead_counts(session: SessionDep, user: CurrentUser) -> CountsOut:
    rows = service.my_leads(session, user) if user.role == StaffRole.COUNSELLOR else []
    return CountsOut(
        open=len(rows),
        not_contacted=sum(1 for r in rows if r["first_contact_at"] is None),
        overdue=sum(1 for r in rows if r["overdue"]),
        unread=sum(1 for r in rows if r["unread"]),
    )


@router.post("/my-leads/{lead_id}/seen", status_code=204, summary="I have read this chat")
def my_lead_seen(lead_id: uuid.UUID, session: SessionDep, user: CurrentUser) -> None:
    handoff_service.mark_seen(session, lead_id, user)
    session.commit()


@router.post("/leads/{lead_id}/chat/take-over", response_model=ChatOut,
             summary="Take the WhatsApp chat over from the AI")  # fmt: skip
def take_over(lead_id: uuid.UUID, session: SessionDep, user: CurrentUser) -> ChatOut:
    info = handoff_service.take_over(session, lead_id, user)
    session.commit()
    return ChatOut(**info)


@router.post("/leads/{lead_id}/chat/hand-back", response_model=ChatOut,
             summary="Give the WhatsApp chat back to the AI")  # fmt: skip
def hand_back(lead_id: uuid.UUID, session: SessionDep, user: CurrentUser) -> ChatOut:
    info = handoff_service.hand_back(session, lead_id, user)
    session.commit()
    return ChatOut(**info)


@router.post("/leads/{lead_id}/chat/reply", response_model=ReplyOut, status_code=201,
             summary="Reply to the student on WhatsApp (inside the 24-hour window)")  # fmt: skip
def reply(
    lead_id: uuid.UUID, body: ReplyIn, request: Request, session: SessionDep, user: CurrentUser
) -> ReplyOut:
    settings = request.app.state.settings
    message = handoff_service.send_reply(session, lead_id, user, body.text, settings=settings)
    session.commit()
    lead = session.get(Lead, lead_id)
    return ReplyOut(
        message_id=message.id,
        touchpoint_id=message.touchpoint_id,
        chat=ChatOut(**handoff_service.chat_info(session, lead)),
    )


def _answers(session, lead_id) -> list[AnswerLine]:
    rows = session.execute(
        select(QualificationAnswer, DataPoint.code, DataPoint.label, AnswerOption.label)
        .join(DataPoint, DataPoint.id == QualificationAnswer.data_point_id)
        .outerjoin(AnswerOption, AnswerOption.id == QualificationAnswer.answer_option_id)
        .where(QualificationAnswer.lead_id == lead_id, QualificationAnswer.is_current.is_(True))
        .order_by(DataPoint.id)
    ).all()
    lines = []
    for answer, code, label, option_label in rows:
        value = option_label or answer.value_text
        if value is None and answer.value_number is not None:
            value = f"{answer.value_number:g}"
        if value is None and answer.value_date is not None:
            value = answer.value_date.isoformat()
        lines.append(
            AnswerLine(
                data_point=code,
                label=label,
                answer=value,
                source=answer.source,
                captured_at=answer.captured_at,
            )
        )
    return lines


@router.get(
    "/my-leads/{lead_id}", response_model=MyLeadDetailOut, summary="One lead, for the counsellor"
)
def my_lead(lead_id: uuid.UUID, session: SessionDep, user: CurrentUser) -> MyLeadDetailOut:
    lead = service.get_lead_for(session, lead_id, user)
    assignment = service.active_assignment(session, lead.id)
    analysis = session.scalars(
        select(AiAnalysis)
        .where(AiAnalysis.lead_id == lead.id, AiAnalysis.summary.is_not(None))
        .order_by(AiAnalysis.id.desc())
        .limit(1)
    ).first()
    score = session.scalars(
        select(ScoreHistory)
        .where(ScoreHistory.lead_id == lead.id)
        .order_by(ScoreHistory.created_at.desc(), ScoreHistory.id.desc())
        .limit(1)
    ).first()
    messages = session.execute(
        select(Message, Conversation.channel)
        .join(Conversation, Conversation.id == Message.conversation_id)
        .where(Message.lead_id == lead.id)
        .order_by(Message.created_at.desc(), Message.id.desc())
        .limit(60)
    ).all()
    outcomes = session.execute(
        select(Disposition, StaffUser.full_name)
        .outerjoin(StaffUser, StaffUser.id == Disposition.staff_id)
        .where(Disposition.lead_id == lead.id)
        .order_by(Disposition.id.desc())
    ).all()
    callbacks = session.scalars(
        select(Callback).where(Callback.lead_id == lead.id).order_by(Callback.due_at.desc())
    ).all()
    owner = session.get(StaffUser, lead.assigned_to) if lead.assigned_to else None
    return MyLeadDetailOut(
        lead_id=lead.id,
        full_name=lead.full_name,
        phone=lead.phone_e164,
        email=lead.email,
        city=lead.city,
        programme_code=lead.programme_code,
        course_enquired=lead.course_enquired,
        status=lead.status,
        tier=lead.current_tier,
        score=float(lead.current_score) if lead.current_score is not None else None,
        score_reason=score.reason if score else None,
        summary=(analysis.summary if analysis else None) or lead.ai_summary,
        next_best_action=analysis.next_best_action if analysis else None,
        assigned_to=owner.full_name if owner else None,
        sla_due_at=assignment.sla_due_at if assignment else None,
        answers=_answers(session, lead.id),
        messages=[
            MessageLine(
                id=m.id,
                channel=channel,
                direction=m.direction,
                sender=m.sender,
                content=m.content,
                created_at=m.created_at,
            )
            for m, channel in reversed(messages)
        ],
        outcomes=[
            OutcomeLine(
                id=d.id,
                disposition=d.disposition,
                notes=d.notes,
                revisit_on=d.revisit_on,
                staff_name=name,
                created_at=d.created_at,
            )
            for d, name in outcomes
        ],
        callbacks=[
            CallbackLine(id=c.id, due_at=c.due_at, status=c.status, requested_via=c.requested_via)
            for c in callbacks
        ],
        chat=ChatOut(**handoff_service.chat_info(session, lead)),
    )


@router.post(
    "/leads/{lead_id}/outcomes",
    response_model=OutcomeOut,
    status_code=status.HTTP_201_CREATED,
    summary="Record an outcome (call result, enrolled, call back, revisit later ...)",
)
def record_outcome(
    lead_id: uuid.UUID, body: OutcomeIn, session: SessionDep, user: CurrentUser
) -> OutcomeOut:
    row = service.record_outcome(
        session,
        lead_id,
        user,
        disposition=body.disposition,
        notes=body.notes,
        revisit_on=body.revisit_on,
        callback_at=body.callback_at,
        score_feedback=body.score_feedback,
    )
    lead = session.get(Lead, lead_id)
    out = OutcomeOut(
        id=row.id,
        disposition=row.disposition,
        lead_status=lead.status,
        assignment_open=service.active_assignment(session, lead_id) is not None,
    )
    session.commit()
    return out


@router.post(
    "/leads/{lead_id}/assign",
    response_model=AssignmentOut,
    summary="Assign or move a lead to a counsellor",
)
def assign(
    lead_id: uuid.UUID, body: AssignIn, request: Request, session: SessionDep, manager: Manager
) -> AssignmentOut:
    row = service.assign(
        session, lead_id, body.staff_id, settings=request.app.state.settings, actor=manager
    )
    out = AssignmentOut(
        id=row.id,
        lead_id=row.lead_id,
        staff_id=row.staff_id,
        reason=row.assignment_reason,
        sla_due_at=row.sla_due_at,
    )
    session.commit()
    return out


@router.get("/counsellors", response_model=list[CounsellorOut], summary="Counsellors and load")
def counsellors(session: SessionDep, _: Manager) -> list[CounsellorOut]:
    counts = service.open_counts(session)
    rows = session.scalars(
        select(StaffUser)
        .where(StaffUser.role == StaffRole.COUNSELLOR, StaffUser.is_active.is_(True))
        .order_by(StaffUser.full_name)
    )
    return [
        CounsellorOut(
            id=s.id,
            full_name=s.full_name,
            languages=list(s.languages or []),
            programme_codes=list(s.programme_codes or []),
            max_open_leads=s.max_open_leads,
            open_leads=counts.get(s.id, 0),
            is_available=s.is_available,
        )
        for s in rows
    ]
