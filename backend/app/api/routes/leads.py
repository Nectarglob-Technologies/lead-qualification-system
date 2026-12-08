"""Leads after import (Steps 12-14): ranked list, details, re-processing, duplicate review.

    GET  /api/v1/leads                      ranked by outreach priority (filters below)
    GET  /api/v1/leads/possible-duplicates  similar name + city, for review
    GET  /api/v1/leads/{id}                 everything known before outreach
    POST /api/v1/leads/process              run cleaning, matching and priority again
    POST /api/v1/leads/{id}/merge           merge this lead into another (keeps history)
    POST /api/v1/leads/{id}/not-duplicate   stop suggesting two leads as duplicates
    POST /api/v1/leads/{id}/consent         record consent given or withdrawn
    POST /api/v1/leads/{id}/lift-opt-out    allow contact again after an opt-out (admins)
    POST /api/v1/leads/{id}/score           score the lead now (Step 20)
    GET  /api/v1/leads/{id}/scores          its score history, newest first

Admins and managers. Test leads made by the test console (Step 18) are left out of every
screen here: they are shown in the test console only.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select

from app.api.deps import AIGatewayDep, PageDep, SessionDep, get_current_user, require_roles
from app.api.pagination import paginate
from app.api.routes.scoring import score_now_out, score_row_out
from app.api.schemas.common import ErrorResponse, Page
from app.api.schemas.leads import (
    AnswerOut,
    ConsentIn,
    LeadCommunicationsOut,
    LeadDetail,
    LeadSummary,
    LiftOptOutIn,
    LiftOptOutOut,
    MergeIn,
    NotDuplicateIn,
    PossibleDuplicateOut,
    ProcessIn,
    ProcessOut,
)
from app.api.schemas.scoring import LeadScoreOut, ScoreNowOut
from app.core.errors import BadRequestError, NotFoundError
from app.models import (
    AnswerOption,
    ConsentRecord,
    Conversation,
    DataPoint,
    Lead,
    LeadContactCheck,
    LeadSourceRecord,
    Message,
    QualificationAnswer,
    StaffUser,
    Touchpoint,
)
from app.models.enums import LeadStatus, ScoreTrigger, StaffRole
from app.services import (
    console_leads,
    lead_cleaning,
    lead_pipeline,
    optin_service,
    scoring_service,
)
from app.services.catalogue_service import today_in_india
from app.services.changes import audit
from app.services.lead_parsing import parse_lead_phone

router = APIRouter(
    prefix="/leads",
    tags=["Leads"],
    dependencies=[Depends(get_current_user)],
    responses={
        401: {"model": ErrorResponse, "description": "Not logged in"},
        403: {"model": ErrorResponse, "description": "Admins and managers only"},
    },
)
Operator = Annotated[StaffUser, Depends(require_roles(StaffRole.ADMIN, StaffRole.MANAGER))]
AdminUser = Annotated[StaffUser, Depends(require_roles(StaffRole.ADMIN))]
MAX_PROCESS = 20000


def _like(text: str) -> str:
    return "%" + text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


@router.get("", response_model=Page[LeadSummary], summary="Leads, highest outreach priority first")
def list_leads(
    session: SessionDep,
    paging: PageDep,
    _: Operator,
    status: LeadStatus | None = None,
    exclusion_reason: Annotated[str | None, Query(max_length=50)] = None,
    programme: Annotated[str | None, Query(max_length=50)] = None,
    min_priority: Annotated[int | None, Query(ge=0, le=100)] = None,
    batch_id: Annotated[int | None, Query(description="Leads from this import batch")] = None,
    include_merged: bool = False,
    q: Annotated[
        str | None, Query(min_length=2, max_length=100, description="Name, phone, email, CRM id")
    ] = None,
) -> Page[LeadSummary]:
    stmt = (
        select(Lead)
        .where(console_leads.real_leads())
        .order_by(
            Lead.outreach_priority.desc().nulls_last(),
            Lead.enquiry_date.desc().nulls_last(),
            Lead.id,
        )
    )
    if not include_merged:
        stmt = stmt.where(Lead.merged_into_lead_id.is_(None))
    if status:
        stmt = stmt.where(Lead.status == str(status))
    if exclusion_reason:
        stmt = stmt.where(Lead.exclusion_reason == exclusion_reason)
    if programme:
        stmt = stmt.where(Lead.programme_code == programme.strip().upper())
    if min_priority is not None:
        stmt = stmt.where(Lead.outreach_priority >= min_priority)
    if batch_id is not None:
        stmt = stmt.where(
            Lead.id.in_(
                select(LeadSourceRecord.lead_id).where(LeadSourceRecord.import_batch_id == batch_id)
            )
            | Lead.merged_into_lead_id.in_(
                select(LeadSourceRecord.lead_id).where(LeadSourceRecord.import_batch_id == batch_id)
            )
        )
    if q:
        pattern = _like(q.strip())
        phone = parse_lead_phone(q)
        conditions = [
            Lead.full_name.ilike(pattern, escape="\\"),
            Lead.email.ilike(pattern, escape="\\"),
            Lead.crm_lead_id == q.strip(),
        ]
        if phone.valid:
            conditions.append(Lead.phone_e164 == phone.e164)
        stmt = stmt.where(or_(*conditions))
    return paginate(session, stmt, paging, LeadSummary)


@router.get(
    "/possible-duplicates",
    response_model=list[PossibleDuplicateOut],
    summary="Leads that may be the same person (similar name, same city)",
)
def possible_duplicates(session: SessionDep, _: Operator, limit: int = Query(100, ge=1, le=500)):
    rows = session.scalars(
        select(LeadContactCheck)
        .where(func.jsonb_array_length(LeadContactCheck.details["possible_duplicates"]) > 0)
        .limit(limit)
    ).all()
    result = []
    for check in rows:
        lead = session.get(Lead, check.lead_id)
        if lead is None or lead.merged_into_lead_id or console_leads.is_test(lead):
            continue
        ids = [uuid.UUID(x) for x in (check.details or {}).get("possible_duplicates", [])]
        similar = [
            x
            for x in session.scalars(select(Lead).where(Lead.id.in_(ids)))
            if x.merged_into_lead_id is None and not console_leads.is_test(x)
        ]
        if similar:
            result.append(
                PossibleDuplicateOut(
                    lead=LeadSummary.model_validate(lead),
                    similar=[LeadSummary.model_validate(x) for x in similar],
                )
            )
    return result


def _answers(session, lead: Lead) -> list[AnswerOut]:
    rows = session.execute(
        select(QualificationAnswer, DataPoint.code, AnswerOption.code)
        .join(DataPoint, DataPoint.id == QualificationAnswer.data_point_id)
        .outerjoin(AnswerOption, AnswerOption.id == QualificationAnswer.answer_option_id)
        .where(QualificationAnswer.lead_id == lead.id, QualificationAnswer.is_current.is_(True))
        .order_by(DataPoint.sort_order)
    ).all()
    return [
        AnswerOut(
            data_point=code,
            answer=option,
            value_text=a.value_text,
            value_number=a.value_number,
            confidence=a.confidence,
            source=a.source,
        )
        for a, code, option in rows
    ]


@router.get("/{lead_id}", response_model=LeadDetail, summary="Everything known about one lead")
def get_lead(lead_id: uuid.UUID, session: SessionDep, _: Operator) -> LeadDetail:
    lead = lead_cleaning.get_lead(session, lead_id)
    if console_leads.is_test(lead):
        raise NotFoundError("This is a test lead: open it in the test console.")
    detail = LeadDetail.model_validate(lead)
    detail.known_answers = _answers(session, lead)
    detail.suppression_reasons = sorted(
        {entry.reason for entry in optin_service.entries(session, lead)}
    )
    detail.start_requested = optin_service.is_blocked(
        session, lead
    ) and optin_service.start_requested(session, lead)
    return detail


@router.post("/process", response_model=ProcessOut, summary="Clean, match and rank leads again")
def process(
    session: SessionDep, operator: Operator, gateway: AIGatewayDep, body: ProcessIn | None = None
) -> ProcessOut:
    body = body or ProcessIn()
    if body.lead_ids:
        ids = list(dict.fromkeys(body.lead_ids))
    else:
        ids = list(
            session.scalars(
                select(Lead.id)
                .where(
                    Lead.status.in_([LeadStatus.NEW, LeadStatus.READY]),
                    Lead.merged_into_lead_id.is_(None),
                    console_leads.real_leads(),
                )
                .limit(MAX_PROCESS + 1)
            )
        )
        if len(ids) > MAX_PROCESS:
            raise BadRequestError(f"More than {MAX_PROCESS} leads: send lead_ids in batches.")
    result = lead_pipeline.process_leads(
        session,
        ids,
        today=today_in_india(),
        gateway=gateway if body.use_ai else None,
        actor=operator,
    )
    session.commit()
    return ProcessOut(
        leads=len(ids),
        counts=result.counts(),
        ai_notes_read=result.ai_notes_read,
        ai_errors=result.ai_errors,
        outcomes=result.outcomes,
    )


@router.post("/{lead_id}/merge", response_model=LeadSummary, summary="Merge into another lead")
def merge(lead_id: uuid.UUID, body: MergeIn, session: SessionDep, operator: Operator):
    duplicate = lead_cleaning.get_lead(session, lead_id)
    primary = lead_cleaning.get_lead(session, body.into_lead_id)
    lead_cleaning.manual_merge(session, duplicate, primary, operator)
    lead_pipeline.process_leads(session, [primary.id], today=today_in_india(), actor=operator)
    session.commit()
    return LeadSummary.model_validate(primary)


@router.post(
    "/{lead_id}/not-duplicate", response_model=LeadSummary, summary="These two are different people"
)
def not_duplicate(
    lead_id: uuid.UUID, body: NotDuplicateIn, session: SessionDep, operator: Operator
):
    lead = lead_cleaning.get_lead(session, lead_id)
    other = lead_cleaning.get_lead(session, body.other_lead_id)
    lead_cleaning.mark_not_duplicate(session, lead, other, operator)
    session.commit()
    return LeadSummary.model_validate(lead)


@router.post("/{lead_id}/consent", response_model=LeadDetail, summary="Record consent")
def add_consent(lead_id: uuid.UUID, body: ConsentIn, session: SessionDep, operator: Operator):
    lead = lead_cleaning.get_lead(session, lead_id)
    record = ConsentRecord(
        channel=body.channel,
        status=body.status,
        source=body.source,
        evidence={"by": str(operator.id), "note": body.note},
    )
    lead.consents.append(record)
    session.flush()
    audit(
        session,
        "consent_record",
        record.id,
        "create",
        operator,
        after={"lead": str(lead.id), "channel": body.channel, "status": body.status},
    )
    session.commit()
    return get_lead(lead_id, session, operator)


@router.post(
    "/{lead_id}/lift-opt-out",
    response_model=LiftOptOutOut,
    summary="Allow contact again after an opt-out (admins, note required)",
)
def lift_opt_out(lead_id: uuid.UUID, body: LiftOptOutIn, session: SessionDep, admin: AdminUser):
    lead = _real_lead(session, lead_id)
    result = optin_service.lift_opt_out(
        session, lead, channels=body.channels, note=body.note, actor=admin
    )
    session.commit()
    return LiftOptOutOut(
        granted=result.granted,
        suppression_removed=len(result.removed),
        reopened=result.reopened,
        lead=get_lead(lead_id, session, admin),
    )


@router.get(
    "/{lead_id}/communications",
    response_model=LeadCommunicationsOut,
    summary="Communication history, including WhatsApp delivery state",
)
def communication_history(lead_id: uuid.UUID, session: SessionDep, _: Operator):
    lead = _real_lead(session, lead_id)
    conversations = session.scalars(
        select(Conversation)
        .where(Conversation.lead_id == lead.id)
        .order_by(Conversation.started_at.desc())
    ).all()
    result = []
    for conversation in conversations:
        messages = session.scalars(
            select(Message)
            .where(Message.conversation_id == conversation.id)
            .order_by(Message.created_at, Message.id)
        ).all()
        items = []
        for message in messages:
            delivery = (
                session.get(Touchpoint, message.touchpoint_id) if message.touchpoint_id else None
            )
            items.append(
                {
                    "id": message.id,
                    "direction": message.direction,
                    "sender": message.sender,
                    "content_type": message.content_type,
                    "content": message.content,
                    "language": message.language,
                    "created_at": message.created_at,
                    "delivery_status": delivery.status if delivery else None,
                    "sent_at": delivery.sent_at if delivery else None,
                    "delivered_at": delivery.delivered_at if delivery else None,
                    "read_at": delivery.read_at if delivery else None,
                    "failed_at": delivery.failed_at if delivery else None,
                    "delivery_error": delivery.error if delivery else None,
                }
            )
        result.append(
            {
                "id": conversation.id,
                "channel": conversation.channel,
                "status": conversation.status,
                "started_at": conversation.started_at,
                "last_message_at": conversation.last_message_at,
                "service_window_ends_at": conversation.service_window_ends_at,
                "messages": items,
            }
        )
    return {"lead_id": lead.id, "conversations": result}


# ---------------------------------------------------------------------------------------
# Step 20: scores
# ---------------------------------------------------------------------------------------
def _real_lead(session, lead_id: uuid.UUID) -> Lead:
    lead = lead_cleaning.get_lead(session, lead_id)
    if console_leads.is_test(lead):
        raise NotFoundError("This is a test lead: open it in the test console.")
    return lead


@router.post("/{lead_id}/score", response_model=ScoreNowOut, summary="Score this lead now")
def score_now(lead_id: uuid.UUID, session: SessionDep, operator: Operator) -> ScoreNowOut:
    lead = _real_lead(session, lead_id)
    outcome = scoring_service.score_lead(
        session, lead.id, trigger=ScoreTrigger.MANUAL, actor=operator
    )
    session.commit()
    return score_now_out(outcome)


@router.get(
    "/{lead_id}/scores", response_model=list[LeadScoreOut], summary="Score history, newest first"
)
def score_history(
    lead_id: uuid.UUID, session: SessionDep, _: Operator, limit: int = Query(50, ge=1, le=200)
) -> list[LeadScoreOut]:
    lead = _real_lead(session, lead_id)
    return [score_row_out(r) for r in scoring_service.history(session, lead.id, limit)]
