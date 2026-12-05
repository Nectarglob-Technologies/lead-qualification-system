"""Conversations with the agent (Step 17a), for testing before the real channels.

    POST /api/v1/conversations                  start (the agent sends its opening message);
                                                an open conversation is returned, not repeated
    POST /api/v1/conversations/{id}/messages    the student says something; the agent answers
    GET  /api/v1/conversations/{id}             messages, what the agent read, and its state
    POST /api/v1/conversations/{id}/analyse     Step 19: analyse it now (summary, sentiment...)
    GET  /api/v1/conversations/{id}/analysis    Step 19: the latest analysis

Admins and managers only for now: WhatsApp and the other channels (Step 23) and the test
console (Step 18) build on these. With AI_PROVIDER=fake the agent uses its rules only.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response, status

from app.api.deps import AIGatewayDep, SessionDep, get_current_user, require_roles
from app.api.schemas.common import ErrorResponse
from app.api.schemas.conversations import (
    AnalysisOut,
    ConversationLeadOut,
    ConversationOut,
    ConversationStartIn,
    ConversationStartOut,
    MessageOut,
    StudentMessageIn,
    TurnOut,
)
from app.core.errors import NotFoundError
from app.models import AiAnalysis, Conversation, Lead, Message, StaffUser
from app.models.enums import StaffRole
from app.services import analysis_service
from app.services import conversation_service as service

router = APIRouter(
    prefix="/conversations",
    tags=["Conversations"],
    dependencies=[Depends(get_current_user)],
    responses={
        401: {"model": ErrorResponse, "description": "Not logged in"},
        403: {"model": ErrorResponse, "description": "Admins and managers only"},
        404: {"model": ErrorResponse, "description": "Lead or conversation not found"},
    },
)
Operator = Annotated[StaffUser, Depends(require_roles(StaffRole.ADMIN, StaffRole.MANAGER))]


def message_out(message: Message) -> MessageOut:
    payload = message.payload or {}
    return MessageOut(
        id=message.id,
        direction=message.direction,
        sender=message.sender,
        content_type=message.content_type,
        content=message.content,
        quick_replies=list(payload.get("quick_replies") or []),
        sources=list(payload.get("sources") or []),
        language=message.language,
        created_at=message.created_at,
        understood=payload.get("understood"),
    )


def conversation_out(session, conversation: Conversation, lead: Lead | None = None, **extra):
    lead = lead or session.get(Lead, conversation.lead_id)
    return dict(
        id=conversation.id,
        lead=ConversationLeadOut.model_validate(lead),
        channel=conversation.channel,
        status=conversation.status,
        started_at=conversation.started_at,
        last_message_at=conversation.last_message_at,
        state=conversation.agent_state or {},
        messages=[message_out(m) for m in service.messages_of(session, conversation.id)],
        **extra,
    )


def _gateway(request: Request, gateway):
    """No AI calls with the offline (fake) provider: the agent's rules do the work."""
    return None if request.app.state.settings.ai_provider == "fake" else gateway


@router.post(
    "",
    response_model=ConversationStartOut,
    summary="Start a conversation with a lead (or get the open one)",
    responses={400: {"model": ErrorResponse, "description": "The lead cannot be contacted"}},
)
def start(
    body: ConversationStartIn,
    request: Request,
    response: Response,
    session: SessionDep,
    operator: Operator,
):
    outcome = service.start(
        session,
        body.lead_id,
        settings=request.app.state.settings,
        channel=body.channel,
        template_code=body.template_code,
        actor=operator,
    )
    session.commit()
    response.status_code = status.HTTP_201_CREATED if outcome.created else status.HTTP_200_OK
    return ConversationStartOut(
        **conversation_out(session, outcome.conversation, outcome.lead, created=outcome.created)
    )


@router.post(
    "/{conversation_id}/messages",
    response_model=TurnOut,
    summary="The student says something; the agent answers",
)
def post_message(
    conversation_id: int,
    body: StudentMessageIn,
    request: Request,
    session: SessionDep,
    gateway: AIGatewayDep,
    operator: Operator,
):
    outcome = service.post_message(
        session,
        conversation_id,
        body.text,
        quick_reply=body.quick_reply,
        settings=request.app.state.settings,
        gateway=_gateway(request, gateway),
        actor=operator,
    )
    session.commit()
    return TurnOut(
        conversation=ConversationOut(**conversation_out(session, outcome.conversation)),
        replies=[message_out(m) for m in outcome.replies],
        detail=outcome.detail,
    )


@router.get(
    "/{conversation_id}",
    response_model=ConversationOut,
    summary="A conversation: messages, what the agent read, and its state",
)
def get(conversation_id: int, session: SessionDep, _: Operator):
    conversation = service.get_conversation(session, conversation_id)
    return ConversationOut(**conversation_out(session, conversation))


def analysis_out(row: AiAnalysis) -> AnalysisOut:
    data = row.extracted or {}
    return AnalysisOut(
        id=row.id,
        conversation_id=row.conversation_id,
        created_at=row.created_at,
        method=data.get("method") or "rules",
        trigger=data.get("trigger") or "manual",
        ai=data.get("ai"),
        model=row.model,
        prompt=data.get("prompt"),
        summary=row.summary,
        sentiment=row.sentiment,
        objections=list(row.objections or []),
        next_best_action=row.next_best_action,
        next_best_action_label=data.get("next_best_action_label"),
        key_facts=list(data.get("key_facts") or []),
        answers_saved=list(data.get("answers_saved") or []),
        dropped=list(data.get("dropped") or []),
        cost_inr=float(row.cost_inr) if row.cost_inr is not None else None,
    )


@router.post(
    "/{conversation_id}/analyse",
    response_model=AnalysisOut,
    summary="Analyse the conversation now (summary, sentiment, objections, next action)",
)
def analyse(
    conversation_id: int,
    request: Request,
    session: SessionDep,
    gateway: AIGatewayDep,
    operator: Operator,
):
    row = analysis_service.analyse(
        session,
        conversation_id,
        gateway=_gateway(request, gateway),
        trigger="manual",
        actor=operator,
    )
    session.commit()
    return analysis_out(row)


@router.get(
    "/{conversation_id}/analysis",
    response_model=AnalysisOut,
    summary="The latest analysis of a conversation",
)
def get_analysis(conversation_id: int, session: SessionDep, _: Operator):
    service.get_conversation(session, conversation_id)
    row = analysis_service.latest(session, conversation_id)
    if row is None:
        raise NotFoundError("This conversation has not been analysed yet.")
    return analysis_out(row)
