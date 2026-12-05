"""Test console (Step 18): try the agent in the browser on test copies of leads.

    GET  /api/v1/console/test-leads                 your test leads, newest first
    POST /api/v1/console/test-leads                 copy a lead (or a blank one) + opening message
    GET  /api/v1/console/test-leads/{id}            everything the console screen shows
    POST /api/v1/console/test-leads/{id}/messages   the student says something
    POST /api/v1/console/test-leads/{id}/reset      archive this copy, start a fresh one
    POST /api/v1/console/test-leads/{id}/analyse    Step 19: analyse the conversation now
    POST /api/v1/console/test-leads/{id}/score      Step 20: score the test lead now

Admins and managers. Only test copies (no phone, no email, webchat only) can be used here:
nothing is sent to a student. The AI mode comes from .env (AI_PROVIDER=fake = rules only).
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Request, status

from app.api.deps import AIGatewayDep, SessionDep, get_current_user, require_roles
from app.api.routes.conversations import analysis_out, conversation_out, message_out
from app.api.routes.scoring import score_row_out
from app.api.schemas.common import ErrorResponse
from app.api.schemas.console import (
    AiModeOut,
    ConsoleLeadIn,
    ConsoleLeadOut,
    ConsoleMessageIn,
    ConsoleTurnOut,
    ConsoleView,
)
from app.api.schemas.conversations import ConversationOut
from app.core.errors import BadRequestError
from app.models import Lead, StaffUser
from app.models.enums import ScoreTrigger, StaffRole
from app.services import analysis_service, scoring_service
from app.services import console_service as service
from app.services.console_leads import RESET_REASON

router = APIRouter(
    prefix="/console",
    tags=["Test console"],
    dependencies=[Depends(get_current_user)],
    responses={
        401: {"model": ErrorResponse, "description": "Not logged in"},
        403: {"model": ErrorResponse, "description": "Admins and managers only"},
        404: {"model": ErrorResponse, "description": "Test lead not found"},
    },
)
Operator = Annotated[StaffUser, Depends(require_roles(StaffRole.ADMIN, StaffRole.MANAGER))]
REFUSED = {400: {"model": ErrorResponse, "description": "Not a test lead, or not allowed"}}


def _ai_mode(settings) -> AiModeOut:
    on = settings.ai_provider != "fake"
    kb = on and settings.agent_kb_answers
    if on:
        note = "AI on: unclear answers are read by the AI" + (
            ", questions answered from the knowledge base." if kb else "."
        )
    else:
        note = "AI off (fake): rules only. Questions are noted for the counsellor."
    return AiModeOut(provider=settings.ai_provider, ai_on=on, kb_answers=kb, note=note)


def _gateway(request: Request, gateway):
    return None if request.app.state.settings.ai_provider == "fake" else gateway


def console_lead_out(session, lead: Lead) -> ConsoleLeadOut:
    out = ConsoleLeadOut.model_validate(lead)
    out.archived = lead.exclusion_reason == RESET_REASON
    conversation = service.latest_conversation(session, lead)
    if conversation is not None:
        out.conversation_id = conversation.id
        out.conversation_status = conversation.status
        out.stage = (conversation.agent_state or {}).get("stage")
    return out


def console_view(session, request: Request, lead_id: uuid.UUID) -> ConsoleView:
    data = service.view(session, lead_id)
    conversation = None
    analysis, analyses = None, 0
    if data.conversation is not None:
        conversation = ConversationOut(**conversation_out(session, data.conversation, data.lead))
        row = analysis_service.latest(session, data.conversation.id)
        analysis = analysis_out(row) if row is not None else None
        analyses = analysis_service.count(session, data.conversation.id)
    return ConsoleView(
        lead=console_lead_out(session, data.lead),
        conversation=conversation,
        state=data.state,
        handover=data.state.get("handover"),
        answers=data.answers,
        missing_required=data.missing_required,
        eligibility=data.eligibility,
        objections=data.objections,
        consents=data.consents,
        start=data.start,
        ai=_ai_mode(request.app.state.settings),
        analysis=analysis,
        analyses=analyses,
        scores=[score_row_out(r) for r in scoring_service.history(session, data.lead.id, 20)],
    )


@router.get("/test-leads", response_model=list[ConsoleLeadOut], summary="Your test leads")
def list_test_leads(session: SessionDep, _: Operator, include_archived: bool = True):
    leads = service.list_test_leads(session, include_archived=include_archived)
    return [console_lead_out(session, lead) for lead in leads]


@router.post(
    "/test-leads",
    response_model=ConsoleView,
    status_code=status.HTTP_201_CREATED,
    summary="Copy a lead (or make a blank one) and start the chat",
    responses=REFUSED,
)
def create_test_lead(
    body: ConsoleLeadIn, request: Request, session: SessionDep, operator: Operator
):
    lead, _ = service.create(
        session,
        service.Start(
            template_lead_id=str(body.template_lead_id) if body.template_lead_id else None,
            full_name=body.full_name,
            programme_code=body.programme_code,
            preferred_language=body.preferred_language,
            copy_answers=body.copy_answers,
        ),
        settings=request.app.state.settings,
        actor=operator,
    )
    session.commit()
    return console_view(session, request, lead.id)


@router.get(
    "/test-leads/{lead_id}",
    response_model=ConsoleView,
    summary="Everything the console shows for a test lead",
    responses=REFUSED,
)
def get_test_lead(lead_id: uuid.UUID, request: Request, session: SessionDep, _: Operator):
    return console_view(session, request, lead_id)


@router.post(
    "/test-leads/{lead_id}/messages",
    response_model=ConsoleTurnOut,
    summary="The student says something; the agent answers",
    responses=REFUSED,
)
def send_message(
    lead_id: uuid.UUID,
    body: ConsoleMessageIn,
    request: Request,
    session: SessionDep,
    gateway: AIGatewayDep,
    operator: Operator,
):
    outcome = service.send(
        session,
        lead_id,
        body.text,
        quick_reply=body.quick_reply,
        settings=request.app.state.settings,
        gateway=_gateway(request, gateway),
        actor=operator,
    )
    session.commit()
    return ConsoleTurnOut(
        replies=[message_out(m) for m in outcome.replies],
        detail=outcome.detail,
        view=console_view(session, request, lead_id),
    )


@router.post(
    "/test-leads/{lead_id}/reset",
    response_model=ConsoleView,
    status_code=status.HTTP_201_CREATED,
    summary="Archive this test copy and start a fresh one",
    responses=REFUSED,
)
def reset_test_lead(lead_id: uuid.UUID, request: Request, session: SessionDep, operator: Operator):
    lead, _ = service.reset(session, lead_id, settings=request.app.state.settings, actor=operator)
    session.commit()
    return console_view(session, request, lead.id)


@router.post(
    "/test-leads/{lead_id}/analyse",
    response_model=ConsoleView,
    summary="Analyse the test lead's conversation now",
    responses=REFUSED,
)
def analyse_test_lead(
    lead_id: uuid.UUID,
    request: Request,
    session: SessionDep,
    gateway: AIGatewayDep,
    operator: Operator,
):
    lead = service.get_test_lead(session, lead_id)
    conversation = service.latest_conversation(session, lead)
    if conversation is None:
        raise BadRequestError("This test lead has no conversation yet.")
    analysis_service.analyse(
        session,
        conversation.id,
        gateway=_gateway(request, gateway),
        trigger="manual",
        actor=operator,
    )
    session.commit()
    return console_view(session, request, lead_id)


@router.post(
    "/test-leads/{lead_id}/score",
    response_model=ConsoleView,
    summary="Score the test lead now (always adds a history row)",
    responses=REFUSED,
)
def score_test_lead(lead_id: uuid.UUID, request: Request, session: SessionDep, operator: Operator):
    lead = service.get_test_lead(session, lead_id)
    scoring_service.score_lead(session, lead.id, trigger=ScoreTrigger.MANUAL, actor=operator)
    session.commit()
    return console_view(session, request, lead_id)
