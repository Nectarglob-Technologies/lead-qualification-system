"""Conversations with the agent (Step 17a): start one, handle a student message, read it back.

The agent's logic is pure (app/services/agent); this file does the database work for it:
  - loads the questions setup for the lead's programme (Step 8, with programme differences)
    and the lead's current answers
  - saves every message, the answers (source = conversation, linked to the message), the
    agent state (lq.conversation.agent_state) and one AI analysis row per AI call
  - runs the Step 16 eligibility check, switches the programme after the student says yes
  - carries out what the agent decided: lead status (engaged, qualified, nurture, closed),
    stop (do-not-contact + suppression + consent withdrawn), wrong number, handover request

One message at a time per conversation: the conversation row is locked during a turn.
Services flush, routes commit. Every change to a lead writes an audit row (actor = agent).
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session, selectinload

from app.ai.errors import AIError
from app.ai.prompts import load_prompt
from app.core.config import Settings
from app.core.errors import AppError, BadRequestError, NotFoundError
from app.models import (
    AiAnalysis,
    AnswerOption,
    ConsentRecord,
    Conversation,
    DataPoint,
    Lead,
    Message,
    Programme,
    QualificationAnswer,
    Touchpoint,
)
from app.models.enums import (
    ActorType,
    AnswerSource,
    ConsentChannel,
    ConsentStatus,
    ContentType,
    ConversationChannel,
    ConversationStatus,
    Direction,
    LeadStatus,
    MessageSender,
    ScoreTrigger,
)
from app.services import (
    analysis_service,
    eligibility_service,
    kb_search,
    lead_cleaning,
    qualification_service,
    scoring_service,
)
from app.services import eligibility as E
from app.services.agent import answers as A
from app.services.agent import flow
from app.services.agent import understand as U
from app.services.agent.planner import EligView
from app.services.agent.setup import (
    Found,
    Known,
    OptionInfo,
    PointInfo,
    QuestionText,
    Setup,
)
from app.services.agent.state import AgentState
from app.services.audit import record_audit
from app.services.catalogue_service import today_in_india
from app.services.changes import audit

logger = logging.getLogger("app.conversation")

PROMPT = "conversation_understand"
ANSWER_PROMPT = "conversation_answer"
TRANSLATE_PROMPT = "conversation_translate"
NOT_STARTABLE = {LeadStatus.CLOSED, LeadStatus.EXCLUDED, LeadStatus.ENROLLED}
CHECK_TO_POINT = {
    "qualification": E.DP_QUALIFICATION,
    "graduation_pct": E.DP_GRADUATION,
    "work_experience": E.DP_EXPERIENCE,
    "age": E.DP_AGE,
}
# Which statuses each agent decision may move a lead from
ENGAGED_FROM = {
    LeadStatus.NEW,
    LeadStatus.READY,
    LeadStatus.IN_OUTREACH,
    LeadStatus.NURTURE,
    LeadStatus.UNRESPONSIVE,
}
NURTURE_FROM = {LeadStatus.NEW, LeadStatus.READY, LeadStatus.IN_OUTREACH, LeadStatus.ENGAGED}
QUALIFIED_FROM = ENGAGED_FROM | {LeadStatus.ENGAGED}
OUTREACH_FROM = {LeadStatus.NEW, LeadStatus.READY}
WHATSAPP_WINDOW = timedelta(hours=24)


def _now() -> datetime:
    return datetime.now(UTC)


# ---------------------------------------------------------------------------------------
# Setup and answers, from the database
# ---------------------------------------------------------------------------------------
@dataclass
class _Ids:
    point_ids: dict[str, int] = field(default_factory=dict)
    option_ids: dict[tuple[str, str], int] = field(default_factory=dict)


def build_setup(session: Session, programme_code: str | None, channel: str) -> tuple[Setup, _Ids]:
    """Active, not-excluded data points for this programme, with the question texts for this
    channel (a channel-specific text wins over the 'any' text)."""
    programme = session.get(Programme, programme_code) if programme_code else None
    effective = {
        row["data_point_id"]: row
        for row in qualification_service.effective_setup(
            session, programme.code if programme else None
        )
    }
    points = session.scalars(
        select(DataPoint).options(
            selectinload(DataPoint.answer_options), selectinload(DataPoint.questions)
        )
    )
    ids = _Ids()
    infos: dict[str, PointInfo] = {}
    for point in points:
        row = effective.get(point.id)
        if row is None or not row["is_active"] or row["is_excluded"]:
            continue
        options = tuple(OptionInfo(o.code, o.label) for o in point.answer_options if o.is_active)
        questions: dict[str, QuestionText] = {}
        exact: set[str] = set()
        for q in point.questions:
            if not q.is_active or q.channel not in (channel, "any"):
                continue
            if q.language in exact:
                continue
            questions[q.language] = QuestionText(
                q.question_text, tuple(str(r) for r in (q.quick_replies or []))
            )
            if q.channel == channel:
                exact.add(q.language)
        infos[point.code] = PointInfo(
            code=point.code,
            label=point.label,
            dimension=point.dimension,
            value_type=point.value_type,
            required=bool(row["is_required"]),
            sort_order=point.sort_order,
            options=options,
            questions=questions,
            hint=point.extraction_hint,
        )
        ids.point_ids[point.code] = point.id
        for option in point.answer_options:
            ids.option_ids[(point.code, option.code)] = option.id

    course_words: list[str] = []
    specialisations: set[str] = set()
    for name, aliases, specs in session.execute(
        select(Programme.name, Programme.aliases, Programme.specialisations).where(
            Programme.is_active.is_(True)
        )
    ):
        course_words.extend(v.lower() for v in (name, *(aliases or [])) if v)
        specialisations.update(s.lower() for s in (specs or []) if s)
    setup = Setup(
        programme_code=programme.code if programme else None,
        programme_name=programme.name if programme else None,
        points=infos,
        course_words=tuple(course_words),
        specialisations=tuple(sorted(specialisations)),
    )
    return setup, ids


def load_known(session: Session, lead_id: uuid.UUID) -> dict[str, Known]:
    rows = session.execute(
        select(QualificationAnswer, DataPoint.code, AnswerOption.code)
        .join(DataPoint, DataPoint.id == QualificationAnswer.data_point_id)
        .outerjoin(AnswerOption, AnswerOption.id == QualificationAnswer.answer_option_id)
        .where(QualificationAnswer.lead_id == lead_id, QualificationAnswer.is_current.is_(True))
        .order_by(QualificationAnswer.captured_at.desc(), QualificationAnswer.id.desc())
    ).all()
    known: dict[str, Known] = {}
    for answer, code, option in rows:
        if code not in known:
            known[code] = Known(option, answer.value_number, answer.value_text, answer.source)
    return known


# ---------------------------------------------------------------------------------------
# Ports: what the flow asks of the database
# ---------------------------------------------------------------------------------------
class _Ports:
    def __init__(self, session, lead, conversation, message, setup, ids, gateway, actor, settings):
        self.settings = settings
        self.session = session
        self.lead = lead
        self.conversation = conversation
        self.message = message
        self.setup = setup
        self.ids = ids
        self.gateway = gateway
        self.actor = actor

    def save_answers(self, answers: list[Found]) -> None:
        for item in answers:
            point_id = self.ids.point_ids.get(item.code)
            if point_id is None:
                continue
            self.session.execute(
                update(QualificationAnswer)
                .where(
                    QualificationAnswer.lead_id == self.lead.id,
                    QualificationAnswer.data_point_id == point_id,
                    QualificationAnswer.is_current.is_(True),
                )
                .values(is_current=False)
            )
            self.session.add(
                QualificationAnswer(
                    lead_id=self.lead.id,
                    data_point_id=point_id,
                    answer_option_id=self.ids.option_ids.get((item.code, item.option_code or "")),
                    value_text=item.text,
                    value_number=None if item.number is None else Decimal(str(item.number)),
                    confidence=Decimal(str(round(min(max(item.confidence, 0), 1), 3))),
                    source=AnswerSource.CONVERSATION,
                    source_message_id=self.message.id,
                    is_current=True,
                )
            )
            self.session.flush()

    def discard_answer(self, code: str) -> None:
        point_id = self.ids.point_ids.get(code)
        if point_id is None:
            return
        self.session.execute(
            update(QualificationAnswer)
            .where(
                QualificationAnswer.lead_id == self.lead.id,
                QualificationAnswer.data_point_id == point_id,
                QualificationAnswer.is_current.is_(True),
            )
            .values(is_current=False)
        )
        _agent_audit(
            self.session,
            "qualification_answer",
            f"{self.lead.id}:{code}",
            "discard",
            after={"reason": "student said the CRM-note answer is wrong", "data_point": code},
        )
        self.session.flush()

    def eligibility(self) -> EligView:
        try:
            check = eligibility_service.check_lead(self.session, self.lead.id, save=True)
        except AppError as error:  # e.g. the lead's programme was switched off
            logger.warning("Eligibility check failed for lead %s: %s", self.lead.id, error)
            return EligView("no_programme")
        return eligibility_view(check)

    def switch_programme(self, code: str) -> tuple[Setup, dict[str, Known]]:
        before = self.lead.programme_code
        self.lead.programme_code = code
        self.session.flush()
        _agent_audit(
            self.session,
            "lead",
            self.lead.id,
            "reroute",
            before={"programme_code": before},
            after={"programme_code": code, "conversation_id": self.conversation.id},
        )
        self.setup, self.ids = build_setup(self.session, code, self.conversation.channel)
        return self.setup, load_known(self.session, self.lead.id)

    def understand_ai(self, text, setup, current, open_codes, language) -> U.Understanding | None:
        if self.gateway is None:
            return U.Understanding(ai="off")
        prompt = load_prompt(PROMPT)
        values = U.ai_prompt_values(text, setup, current, open_codes, _today(), language)
        try:
            result = self.gateway.generate_structured(
                U.AiUnderstanding,
                prompt.render(**values),
                max_tokens=500,
                purpose="conversation_understand",
                prompt_ref=prompt.ref,
            )
        except AIError as error:
            logger.warning("AI could not read a message (lead %s): %s", self.lead.id, error.kind)
            return None
        self.session.add(
            AiAnalysis(
                lead_id=self.lead.id,
                conversation_id=self.conversation.id,
                model=result.usage.model,
                extracted={
                    "source": "conversation",
                    "message_id": self.message.id,
                    "prompt": result.prompt,
                    **result.data.model_dump(mode="json"),
                },
                tokens_in=result.usage.tokens_in,
                tokens_out=result.usage.tokens_out,
                cost_inr=result.usage.cost_inr,
            )
        )
        allowed = set(open_codes) | ({current} if current else set())
        return U.apply_ai(result.data, setup, allowed)

    def kb_answer(self, message, *, setup, language, objection=None, query=None) -> A.KbAnswer:
        """Search the knowledge base, let the AI answer from the passages, check the answer."""
        if self.gateway is None:
            return A.KbAnswer(A.OFF, reason="no AI (AI_PROVIDER=fake)")
        try:
            found = kb_search.search(
                self.session,
                self.gateway,
                query or message,
                programme_code=setup.programme_code,
                limit=self.settings.agent_kb_passages,
            )
        except AIError as error:
            logger.warning("Knowledge-base search failed (lead %s): %s", self.lead.id, error.kind)
            return A.KbAnswer(A.FAILED, reason=f"search failed: {error.kind}")
        except ValueError:
            return A.KbAnswer(A.NO_ANSWER, reason="the question is too short")
        passages = [
            A.Passage(h.chunk_id, h.document_id, h.title, h.content, h.section, h.page_no)
            for h in found.hits
        ]
        if not passages:
            return A.KbAnswer(A.NO_ANSWER, reason="nothing found in the knowledge base")
        prompt = load_prompt(ANSWER_PROMPT)
        values = A.prompt_values(
            message,
            passages,
            language=language,
            brand=self.settings.agent_brand_name,
            programme=setup.programme_name,
            objection=objection,
        )
        try:
            result = self.gateway.generate_structured(
                A.AiAnswerOut,
                prompt.render(**values),
                max_tokens=400,
                purpose="conversation_answer",
                prompt_ref=prompt.ref,
            )
        except AIError as error:
            logger.warning("AI could not answer (lead %s): %s", self.lead.id, error.kind)
            return A.KbAnswer(A.FAILED, reason=error.kind, calls=1)
        answer = A.check(result.data, passages)
        answer.calls = 1
        self.session.add(
            AiAnalysis(
                lead_id=self.lead.id,
                conversation_id=self.conversation.id,
                model=result.usage.model,
                extracted={
                    "source": "conversation_answer",
                    "message_id": self.message.id,
                    "prompt": result.prompt,
                    "question": message,
                    "objection": objection,
                    "search": query or message,
                    "passages": [p.chunk_id for p in passages],
                    "status": answer.status,
                    "reason": answer.reason,
                    **result.data.model_dump(mode="json"),
                },
                tokens_in=result.usage.tokens_in,
                tokens_out=result.usage.tokens_out,
                cost_inr=result.usage.cost_inr,
            )
        )
        return answer

    def translate(self, text: str, language: str) -> tuple[str | None, int]:
        if self.gateway is None:
            return None, 0
        prompt = load_prompt(TRANSLATE_PROMPT)
        try:
            result = self.gateway.generate_structured(
                A.TranslationOut,
                prompt.render(text=text, language=A.language_name(language)),
                max_tokens=200,
                purpose="conversation_translate",
                prompt_ref=prompt.ref,
            )
        except AIError as error:
            logger.warning("AI could not translate a question: %s", error.kind)
            return None, 1
        translated = A.check_translation(text, result.data)
        self.session.add(
            AiAnalysis(
                lead_id=self.lead.id,
                conversation_id=self.conversation.id,
                model=result.usage.model,
                extracted={
                    "source": "conversation_translate",
                    "message_id": self.message.id,
                    "prompt": result.prompt,
                    "original": text,
                    "language": language,
                    "accepted": translated is not None,
                    **result.data.model_dump(mode="json"),
                },
                tokens_in=result.usage.tokens_in,
                tokens_out=result.usage.tokens_out,
                cost_inr=result.usage.cost_inr,
            )
        )
        return translated, 1


def _today() -> date:
    return today_in_india()


def eligibility_view(check: eligibility_service.LeadCheck) -> EligView:
    enquired = check.enquired
    decisions = [enquired] if enquired else list(check.checked)
    missing: list[str] = []
    relevant: list[str] = []
    for item in decisions:
        for code in item.decision.missing:
            if code not in missing:
                missing.append(code)
        for c in item.decision.checks:
            code = CHECK_TO_POINT.get(c.rule)
            if code and code not in relevant:
                relevant.append(code)
    route_to = check.route_to
    if enquired and route_to == enquired.programme.code:
        route_to = None
    route_name = next(
        (a.programme.name for a in check.alternatives if a.programme.code == route_to), None
    )
    return EligView(
        outcome=check.outcome,
        missing=missing,
        relevant=relevant,
        route_to=route_to,
        route_name=route_name,
        summary=enquired.decision.summary() if enquired else "",
        programme_code=enquired.programme.code if enquired else None,
    )


# ---------------------------------------------------------------------------------------
# Lead changes
# ---------------------------------------------------------------------------------------
def _agent_audit(session, entity, entity_id, action, *, before=None, after=None) -> None:
    record_audit(
        session,
        entity=entity,
        entity_id=entity_id,
        action=action,
        actor_type=ActorType.AGENT,
        before=before,
        after=after,
    )


def _set_status(session, lead: Lead, status: str, allowed: set, *, reason: str | None = None):
    if lead.status not in allowed or (lead.status == status and lead.close_reason == reason):
        return
    before = {"status": lead.status, "close_reason": lead.close_reason}
    lead.status = status
    if status == LeadStatus.CLOSED:
        lead.close_reason = reason
    _agent_audit(
        session,
        "lead",
        lead.id,
        "status",
        before=before,
        after={"status": status, "close_reason": lead.close_reason},
    )


ANY_BUT_ENROLLED = set(LeadStatus) - {LeadStatus.ENROLLED}


def _apply(session, lead: Lead, conversation: Conversation, message: Message, actions) -> None:
    for action in actions:
        kind = action.kind
        if kind == flow.ENGAGED:
            _set_status(session, lead, LeadStatus.ENGAGED, ENGAGED_FROM)
        elif kind == flow.NURTURE:
            _set_status(session, lead, LeadStatus.NURTURE, NURTURE_FROM)
        elif kind == flow.QUALIFIED:
            _set_status(session, lead, LeadStatus.QUALIFIED, QUALIFIED_FROM)
        elif kind == flow.OPT_OUT:
            _opt_out(session, lead, conversation, message, action.data.get("phrase"))
        elif kind == flow.WRONG_NUMBER:
            lead_cleaning.add_suppression(
                session, phone=lead.phone_e164, email=None, reason="wrong_number"
            )
            _set_status(session, lead, LeadStatus.CLOSED, ANY_BUT_ENROLLED, reason="wrong_number")
            conversation.status = ConversationStatus.CLOSED
        elif kind == flow.NOT_INTERESTED:
            reason = action.data.get("reason") or "not_interested"
            _set_status(session, lead, LeadStatus.CLOSED, ANY_BUT_ENROLLED, reason=reason)
            conversation.status = ConversationStatus.CLOSED
        elif kind == flow.CLOSE:
            conversation.status = ConversationStatus.CLOSED
        elif kind == flow.HANDOVER:
            _agent_audit(
                session,
                "conversation",
                conversation.id,
                "handover_requested",
                after={
                    "lead_id": str(lead.id),
                    "reason": action.data.get("reason"),
                    "note": action.data.get("note"),
                },
            )
        elif kind == flow.OBJECTION:
            data = action.data
            session.add(
                AiAnalysis(
                    lead_id=lead.id,
                    conversation_id=conversation.id,
                    model="agent-rules" if data.get("detected_by") == "rules" else "agent-ai",
                    extracted={
                        "source": "conversation_objection",
                        "message_id": message.id,
                        **data,
                    },
                    objections=[
                        {
                            "kind": data.get("kind"),
                            "repeated": bool(data.get("repeated")),
                            "message_id": message.id,
                        }
                    ],
                )
            )
        if kind in (flow.CLOSE, flow.WRONG_NUMBER, flow.NOT_INTERESTED):
            _agent_audit(
                session,
                "conversation",
                conversation.id,
                "close",
                after={"reason": action.data.get("reason") or kind},
            )


def _opt_out(session, lead, conversation, message, phrase) -> None:
    if not lead.do_not_contact:
        lead.do_not_contact = True
        _agent_audit(
            session,
            "lead",
            lead.id,
            "do_not_contact",
            before={"do_not_contact": False},
            after={"do_not_contact": True, "source": "stop_keyword"},
        )
    lead_cleaning.add_suppression(
        session, phone=lead.phone_e164, email=lead.email, reason="opted_out"
    )
    session.add(
        ConsentRecord(
            lead_id=lead.id,
            channel=ConsentChannel.ALL,
            status=ConsentStatus.WITHDRAWN,
            source="stop_keyword",
            evidence={
                "conversation_id": conversation.id,
                "message_id": message.id,
                "channel": conversation.channel,
                "matched": phrase,
            },
        )
    )
    _set_status(session, lead, LeadStatus.CLOSED, ANY_BUT_ENROLLED, reason="opted_out")
    conversation.status = ConversationStatus.CLOSED
    _agent_audit(session, "conversation", conversation.id, "close", after={"reason": "opted_out"})


# ---------------------------------------------------------------------------------------
# Messages
# ---------------------------------------------------------------------------------------
def _first_name(lead: Lead) -> str | None:
    name = (lead.first_name or "").strip() or ((lead.full_name or "").strip().split() or [""])[0]
    return name.title() if name else None


def _agent_messages(session, conversation, lead, replies, language) -> list[Message]:
    saved = []
    for reply in replies:
        touchpoint = None
        if conversation.channel == ConversationChannel.WHATSAPP:
            touchpoint = Touchpoint(
                lead_id=lead.id,
                channel=ConversationChannel.WHATSAPP,
                direction=Direction.OUTBOUND,
                provider="whatsapp_cloud",
                status="queued",
            )
            session.add(touchpoint)
            session.flush()
        message = Message(
            conversation_id=conversation.id,
            lead_id=lead.id,
            direction=Direction.OUTBOUND,
            sender=MessageSender.AGENT,
            content_type=ContentType.TEXT,
            content=reply.text,
            payload=_reply_payload(reply),
            language=language,
            touchpoint_id=touchpoint.id if touchpoint else None,
        )
        session.add(message)
        saved.append(message)
    session.flush()
    return saved


def _reply_payload(reply) -> dict | None:
    payload = {}
    if reply.quick_replies:
        payload["quick_replies"] = list(reply.quick_replies)
    if getattr(reply, "sources", None):
        payload["sources"] = list(reply.sources)
    return payload or None


def get_conversation(session: Session, conversation_id: int) -> Conversation:
    conversation = session.get(Conversation, conversation_id)
    if conversation is None:
        raise NotFoundError("Conversation not found.")
    return conversation


def messages_of(session: Session, conversation_id: int) -> list[Message]:
    return list(
        session.scalars(
            select(Message).where(Message.conversation_id == conversation_id).order_by(Message.id)
        )
    )


@dataclass
class TurnOutcome:
    conversation: Conversation
    lead: Lead
    inbound: Message | None
    replies: list[Message]
    detail: dict[str, Any]
    created: bool = False


def _whatsapp_template(session: Session, lead: Lead, template_code: str | None):
    """WhatsApp consent granted and an approved template (with Meta's name), else refused."""
    from app.models import ConsentRecord, MessageTemplate

    consent = session.scalar(
        select(ConsentRecord)
        .where(
            ConsentRecord.lead_id == lead.id,
            ConsentRecord.channel.in_(["whatsapp", "all"]),
        )
        .order_by(ConsentRecord.recorded_at.desc(), ConsentRecord.id.desc())
        .limit(1)
    )
    if consent is None or consent.status != "granted":
        raise BadRequestError("WhatsApp consent must be recorded before sending a template.")
    if not template_code:
        raise BadRequestError("Choose an approved WhatsApp template to start this conversation.")
    candidates = session.scalars(
        select(MessageTemplate).where(
            MessageTemplate.code == template_code,
            MessageTemplate.channel == "whatsapp",
            MessageTemplate.approval_status == "approved",
            MessageTemplate.is_active.is_(True),
        )
    ).all()
    wanted = "hi" if (lead.preferred_language or "").strip().lower().startswith("hi") else "en"
    template = next((t for t in candidates if t.language == wanted), None) or (
        candidates[0] if candidates else None
    )
    if template is None or not template.provider_template_name:
        raise BadRequestError("The WhatsApp template is missing or is not approved by Meta.")
    return template


def _queue_whatsapp_template(
    session: Session, conversation, lead: Lead, template, setup
) -> Message:
    """Queue an approved WhatsApp template in the conversation (the worker sends it)."""
    values = {
        "first_name": _first_name(lead) or "there",
        "programme": setup.programme_name or lead.course_enquired or "your programme",
    }
    params = []
    for variable in template.variables or []:
        if variable not in values:
            raise BadRequestError(f"WhatsApp template variable '{variable}' is not supported.")
        params.append({"type": "text", "text": values[variable]})
    rendered = template.body
    for key, value in values.items():
        rendered = rendered.replace("{{" + key + "}}", value)
    touchpoint = Touchpoint(
        lead_id=lead.id,
        channel=ConversationChannel.WHATSAPP,
        direction=Direction.OUTBOUND,
        template_id=template.id,
        provider="whatsapp_cloud",
        status="queued",
    )
    session.add(touchpoint)
    session.flush()
    message = Message(
        conversation_id=conversation.id,
        lead_id=lead.id,
        touchpoint_id=touchpoint.id,
        direction=Direction.OUTBOUND,
        sender=MessageSender.AGENT,
        content_type="template",
        content=rendered,
        language=template.language,
        payload={
            "template_name": template.provider_template_name,
            "language": template.language,
            "components": ([{"type": "body", "parameters": params}] if params else []),
        },
    )
    session.add(message)
    session.flush()
    return message


def send_whatsapp_template(
    session: Session, lead_id: uuid.UUID, template_code: str, *, settings: Settings, actor=None
) -> Message:
    """Step 22 (campaigns): send a WhatsApp template to a lead. Starts the WhatsApp
    conversation if there is none open, else queues the template in the open one (e.g. a
    follow-up on day 2). Same checks as start()."""
    open_chat = session.scalar(
        select(Conversation)
        .where(
            Conversation.lead_id == lead_id,
            Conversation.channel == ConversationChannel.WHATSAPP,
            Conversation.status == ConversationStatus.OPEN,
        )
        .order_by(Conversation.id.desc())
        .limit(1)
    )
    if open_chat is None:
        outcome = start(
            session,
            lead_id,
            settings=settings,
            channel=ConversationChannel.WHATSAPP,
            template_code=template_code,
            actor=actor,
        )
        return outcome.replies[0]
    lead = session.get(Lead, lead_id)
    if lead.do_not_contact:
        raise BadRequestError("This lead asked not to be contacted.")
    reason = lead_cleaning.suppressed(session, lead)
    if reason:
        raise BadRequestError(f"This lead's phone or email is on the suppression list ({reason}).")
    if lead.status in NOT_STARTABLE:
        raise BadRequestError(f"This lead is {lead.status}; a conversation cannot be started.")
    if not settings.whatsapp_enabled:
        raise BadRequestError("WhatsApp integration is disabled.")
    template = _whatsapp_template(session, lead, template_code)
    setup, _ = build_setup(session, lead.programme_code, ConversationChannel.WHATSAPP)
    message = _queue_whatsapp_template(session, open_chat, lead, template, setup)
    open_chat.last_message_at = _now()
    audit(
        session,
        "conversation",
        open_chat.id,
        "template_queued",
        actor,
        after={"lead_id": str(lead.id), "template": template.code},
    )
    return message


def start(
    session: Session,
    lead_id: uuid.UUID,
    *,
    settings: Settings,
    channel: str = ConversationChannel.WEBCHAT,
    template_code: str | None = None,
    actor=None,
) -> TurnOutcome:
    """Start a conversation with the agent's opening message (or return the open one)."""
    lead = session.get(Lead, lead_id)
    if lead is None:
        raise NotFoundError("Lead not found.")
    if lead.merged_into_lead_id:
        raise BadRequestError("This lead was merged into another lead. Use that lead instead.")
    if lead.do_not_contact:
        raise BadRequestError("This lead asked not to be contacted.")
    reason = lead_cleaning.suppressed(session, lead)
    if reason:
        raise BadRequestError(f"This lead's phone or email is on the suppression list ({reason}).")
    if lead.status in NOT_STARTABLE:
        raise BadRequestError(f"This lead is {lead.status}; a conversation cannot be started.")
    if channel not in set(ConversationChannel):
        raise BadRequestError(f"Unknown channel '{channel}'.")
    if channel == ConversationChannel.WHATSAPP and not settings.whatsapp_enabled:
        raise BadRequestError("WhatsApp integration is disabled.")
    existing = session.scalar(
        select(Conversation)
        .where(
            Conversation.lead_id == lead.id,
            Conversation.channel == channel,
            Conversation.status == ConversationStatus.OPEN,
        )
        .order_by(Conversation.id.desc())
        .limit(1)
    )
    if existing is not None:
        return TurnOutcome(existing, lead, None, [], {"existing": True})

    template = None
    if channel == ConversationChannel.WHATSAPP:
        template = _whatsapp_template(session, lead, template_code)
    language = "hi" if (lead.preferred_language or "").strip().lower().startswith("hi") else "en"
    state = AgentState(language=language)
    setup, _ = build_setup(session, lead.programme_code, channel)
    conversation = Conversation(
        lead_id=lead.id, channel=channel, status=ConversationStatus.OPEN, agent_state={}
    )
    session.add(conversation)
    session.flush()
    if channel == ConversationChannel.WHATSAPP:
        message = _queue_whatsapp_template(session, conversation, lead, template, setup)
        replies = [message]
        result_detail = {"queued_template": template.code}
    else:
        result = flow.opening(
            state,
            setup,
            name=_first_name(lead),
            brand=settings.agent_brand_name,
            programme=setup.programme_name or lead.course_enquired,
        )
        replies = _agent_messages(session, conversation, lead, result.replies, state.language)
        result_detail = result.detail
    now = _now()
    conversation.agent_state = state.to_dict()
    conversation.last_message_at = now
    if channel != ConversationChannel.WHATSAPP:
        lead.last_outbound_at = now
    _set_status(session, lead, LeadStatus.IN_OUTREACH, OUTREACH_FROM)
    audit(
        session,
        "conversation",
        conversation.id,
        "start",
        actor,
        after={"lead_id": str(lead.id), "channel": channel},
    )
    session.flush()
    return TurnOutcome(conversation, lead, None, replies, result_detail, created=True)


def post_message(
    session: Session,
    conversation_id: int,
    text: str | None,
    *,
    settings: Settings,
    quick_reply: str | None = None,
    gateway=None,
    actor=None,
    today: date | None = None,
    touchpoint_id: int | None = None,
    received_at: datetime | None = None,
) -> TurnOutcome:
    """One student message: save it, let the agent answer, carry out what it decided.
    gateway=None means no AI (the rules still work)."""
    conversation = session.scalar(
        select(Conversation).where(Conversation.id == conversation_id).with_for_update()
    )
    if conversation is None:
        raise NotFoundError("Conversation not found.")
    lead = session.get(Lead, conversation.lead_id, with_for_update=True)
    content = " ".join((quick_reply or text or "").split())
    if not content:
        raise BadRequestError("The message is empty.")
    now = received_at or _now()
    inbound = Message(
        conversation_id=conversation.id,
        lead_id=lead.id,
        direction=Direction.INBOUND,
        sender=MessageSender.STUDENT,
        content_type=ContentType.BUTTON if quick_reply else ContentType.TEXT,
        content=content,
        touchpoint_id=touchpoint_id,
        created_at=now,
    )
    session.add(inbound)
    session.flush()

    state = AgentState.from_dict(conversation.agent_state)
    stage_before = state.stage
    before = _score_inputs(state, lead)
    setup, ids = build_setup(session, lead.programme_code, conversation.channel)
    known = load_known(session, lead.id)
    ports = _Ports(session, lead, conversation, inbound, setup, ids, gateway, actor, settings)
    turn = flow.Turn(
        state,
        setup,
        known,
        ports,
        today=today or today_in_india(),
        max_turns=settings.agent_max_turns,
        max_attempts=settings.agent_max_attempts,
        name=_first_name(lead),
        max_ai_calls=settings.agent_max_ai_calls,
        kb_answers=settings.agent_kb_answers,
    )
    result = turn.run(flow.Incoming(content, quick_reply))
    if not result.detail.get("counsellor_mode"):
        result.detail["actions"] = [a.as_dict() for a in result.actions]

    inbound.language = state.language
    inbound.payload = {"quick_reply": quick_reply, "understood": result.detail}
    _apply(session, lead, conversation, inbound, result.actions)
    replies = _agent_messages(session, conversation, lead, result.replies, state.language)

    conversation.agent_state = state.to_dict()
    conversation.last_message_at = max(filter(None, (conversation.last_message_at, now)))
    if conversation.channel == ConversationChannel.WHATSAPP:
        proposed_window = now + WHATSAPP_WINDOW
        if (
            conversation.service_window_ends_at is None
            or proposed_window > conversation.service_window_ends_at
        ):
            conversation.service_window_ends_at = proposed_window
    if lead.last_outbound_at is not None:
        lead.last_two_way_at = now
    lead.last_inbound_at = max(filter(None, (lead.last_inbound_at, now)))
    if replies and conversation.channel != ConversationChannel.WHATSAPP:
        lead.last_outbound_at = max(filter(None, (lead.last_outbound_at, now)))
    session.flush()
    if state.stage != stage_before and state.stage in analysis_service.MILESTONES:
        result.detail["analysis"] = _analyse_at_milestone(session, conversation, gateway, actor)
    if result.detail.get("answers") or _score_inputs(state, lead) != before:
        trigger = ScoreTrigger.ANSWER if result.detail.get("answers") else ScoreTrigger.MESSAGE
        result.detail["score"] = scoring_service.score_quietly(
            session, lead.id, trigger=trigger, actor=actor
        )
    return TurnOutcome(conversation, lead, inbound, replies, result.detail)


def _score_inputs(state: AgentState, lead: Lead) -> tuple:
    """Step 20: what the score depends on besides answers (a change means: score again)."""
    return (
        state.stage,
        (state.eligibility or {}).get("outcome"),
        lead.programme_code,
        lead.close_reason,
    )


def _analyse_at_milestone(session, conversation, gateway, actor) -> dict:
    """Step 19: analyse when the conversation is handed over, done or closed. A problem here
    never breaks the student's turn (it runs in a savepoint)."""
    try:
        with session.begin_nested():
            row = analysis_service.analyse(
                session,
                conversation.id,
                gateway=gateway,
                trigger="milestone",
                actor=actor,
                rescore=False,  # the turn scores once, after this
            )
        return {"id": row.id, "method": row.extracted.get("method"), "sentiment": row.sentiment}
    except Exception:  # noqa: BLE001 - logged; the turn itself is already saved
        logger.exception("Analysis failed for conversation %s", conversation.id)
        return {"error": "analysis failed, see the server log"}
