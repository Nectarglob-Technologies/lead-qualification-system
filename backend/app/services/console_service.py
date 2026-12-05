"""The test console (Step 18): try the agent in the browser on test copies of leads.

    create      a test copy of a lead (or a blank test lead) + the agent's opening message
    reset       close the copy's chat, archive the copy, make a fresh one from the same start
    send        a student message, through the normal conversation service
    view        everything the console screen shows, in one go

Safety: a test copy has no phone and no email (a test "stop" or "wrong number" never touches
the suppression list), no city (it is never suggested as a duplicate of the real lead), the
`webchat` channel only, and is hidden from the regular lead screens. Every console action
refuses leads that are not test copies. The agent itself is not changed in any way.
"""

from __future__ import annotations

import secrets
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select

from app.core.config import Settings
from app.core.errors import BadRequestError, NotFoundError
from app.models import (
    AiAnalysis,
    AnswerOption,
    ConsentRecord,
    Conversation,
    DataPoint,
    EligibilityResult,
    Lead,
    Programme,
    QualificationAnswer,
)
from app.models.enums import ConversationChannel, ConversationStatus, LeadStatus
from app.services import conversation_service, eligibility_service
from app.services.agent import planner
from app.services.agent.replies import known_value
from app.services.agent.setup import UNCONFIRMED_SOURCES
from app.services.changes import audit
from app.services.console_leads import (
    RESET_REASON,
    TEST_PREFIX,
    TEST_SOURCE,
    console_leads_only,
    is_test,
)

CHANNEL = ConversationChannel.WEBCHAT
LANGUAGES = ("en", "hi")
MAX_LIST = 100


@dataclass
class Start:
    """How a test copy was made, kept on the copy (raw_import) so reset can repeat it."""

    template_lead_id: str | None = None
    full_name: str | None = None
    programme_code: str | None = None
    preferred_language: str | None = None
    copy_answers: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {
            "template_lead_id": self.template_lead_id,
            "full_name": self.full_name,
            "programme_code": self.programme_code,
            "preferred_language": self.preferred_language,
            "copy_answers": self.copy_answers,
        }

    @classmethod
    def of(cls, lead: Lead) -> Start:
        data = (lead.raw_import or {}).get("test_console") or {}
        return cls(
            template_lead_id=data.get("template_lead_id"),
            full_name=data.get("full_name"),
            programme_code=data.get("programme_code"),
            preferred_language=data.get("preferred_language"),
            copy_answers=bool(data.get("copy_answers")),
        )


def _now() -> datetime:
    return datetime.now(UTC)


def get_test_lead(session, lead_id: uuid.UUID) -> Lead:
    lead = session.get(Lead, lead_id)
    if lead is None:
        raise NotFoundError("Test lead not found.")
    if not is_test(lead):
        raise BadRequestError(
            "Only test leads made in the test console can be used here, never real leads."
        )
    return lead


def _crm_id(template: Lead | None) -> str:
    base = (template.crm_lead_id if template and template.crm_lead_id else "BLANK")[:40]
    return f"{TEST_PREFIX}{base}-{_now():%Y%m%d-%H%M%S}-{secrets.token_hex(2)}"


def _programme(session, code: str | None) -> str | None:
    if not code:
        return None
    programme = session.get(Programme, code.strip().upper())
    if programme is None or not programme.is_active:
        raise BadRequestError(f"Programme '{code}' is not an active programme.")
    return programme.code


def create(session, start: Start, *, settings: Settings, actor=None):
    """A test copy (or blank test lead) and the agent's opening message."""
    template = None
    if start.template_lead_id:
        template = session.get(Lead, uuid.UUID(str(start.template_lead_id)))
        if template is None:
            raise NotFoundError("Template lead not found.")
        if is_test(template):
            raise BadRequestError("Pick a real lead as the template, not a test lead.")
    elif not (start.full_name or "").strip():
        raise BadRequestError("A blank test lead needs a name.")

    language = (start.preferred_language or "").strip().lower() or None
    if language and language not in LANGUAGES:
        raise BadRequestError("Language must be 'en' or 'hi'.")
    if template is not None:
        name = (start.full_name or template.full_name or template.crm_lead_id or "Lead").strip()
        programme = start.programme_code or template.programme_code
        language = language or template.preferred_language
    else:
        name = start.full_name.strip()
        programme = start.programme_code
    programme = _programme(session, programme)
    start = Start(
        template_lead_id=str(template.id) if template else None,
        full_name=name,
        programme_code=programme,
        preferred_language=language,
        copy_answers=bool(start.copy_answers and template is not None),
    )
    first = name.split()[0] if name.split() else None
    lead = Lead(
        crm_lead_id=_crm_id(template),
        full_name=f"{name} (test)",
        first_name=(template.first_name if template and template.first_name else first),
        preferred_language=language,
        lead_source=TEST_SOURCE,
        enquiry_date=template.enquiry_date if template else None,
        course_enquired=template.course_enquired if template else None,
        programme_code=programme,
        status=LeadStatus.READY,
        raw_import={"test_console": start.as_dict()},
    )  # no phone, email or city: see the module notes
    session.add(lead)
    session.flush()
    copied = _copy_note_answers(session, template, lead) if start.copy_answers else 0
    audit(
        session,
        "lead",
        lead.id,
        "create_test_lead",
        actor,
        after={**start.as_dict(), "answers_copied": copied, "crm_lead_id": lead.crm_lead_id},
    )
    outcome = conversation_service.start(session, lead.id, settings=settings, channel=CHANNEL,
                                         actor=actor)  # fmt: skip
    return lead, outcome


def _copy_note_answers(session, template: Lead, lead: Lead) -> int:
    """Current answers that came from CRM notes / imports (the agent confirms these)."""
    rows = session.scalars(
        select(QualificationAnswer).where(
            QualificationAnswer.lead_id == template.id,
            QualificationAnswer.is_current.is_(True),
            QualificationAnswer.source.in_(sorted(UNCONFIRMED_SOURCES)),
        )
    ).all()
    for row in rows:
        session.add(
            QualificationAnswer(
                lead_id=lead.id,
                data_point_id=row.data_point_id,
                answer_option_id=row.answer_option_id,
                value_text=row.value_text,
                value_number=row.value_number,
                confidence=row.confidence,
                source=row.source,
                is_current=True,
            )
        )
    session.flush()
    return len(rows)


def reset(session, lead_id: uuid.UUID, *, settings: Settings, actor=None):
    """Close the copy's chat, archive the copy and start again from the same template."""
    old = get_test_lead(session, lead_id)
    for conversation in session.scalars(
        select(Conversation).where(
            Conversation.lead_id == old.id, Conversation.status == ConversationStatus.OPEN
        )
    ):
        conversation.status = ConversationStatus.CLOSED
        audit(session, "conversation", conversation.id, "close", actor,
              after={"reason": "test console reset"})  # fmt: skip
    if old.status != LeadStatus.EXCLUDED or old.exclusion_reason != RESET_REASON:
        before = {"status": old.status, "exclusion_reason": old.exclusion_reason}
        old.status = LeadStatus.EXCLUDED
        old.exclusion_reason = RESET_REASON
        audit(session, "lead", old.id, "archive_test_lead", actor, before=before,
              after={"status": old.status, "exclusion_reason": RESET_REASON})  # fmt: skip
    session.flush()
    start = Start.of(old)
    if start.template_lead_id and session.get(Lead, uuid.UUID(start.template_lead_id)) is None:
        start = Start(full_name=start.full_name, programme_code=start.programme_code,
                      preferred_language=start.preferred_language)  # fmt: skip
    return create(session, start, settings=settings, actor=actor)


def latest_conversation(session, lead: Lead) -> Conversation | None:
    return session.scalar(
        select(Conversation)
        .where(Conversation.lead_id == lead.id, Conversation.channel == CHANNEL)
        .order_by(Conversation.id.desc())
        .limit(1)
    )


def send(session, lead_id: uuid.UUID, text, *, quick_reply=None, settings, gateway, actor=None):
    lead = get_test_lead(session, lead_id)
    conversation = latest_conversation(session, lead)
    if conversation is None:
        raise BadRequestError("This test lead has no conversation: reset it to start one.")
    return conversation_service.post_message(
        session,
        conversation.id,
        text,
        quick_reply=quick_reply,
        settings=settings,
        gateway=gateway,
        actor=actor,
    )


def list_test_leads(session, *, include_archived: bool = True) -> list[Lead]:
    stmt = (
        select(Lead)
        .where(console_leads_only())
        .order_by(Lead.created_at.desc(), Lead.crm_lead_id.desc())
        .limit(MAX_LIST)
    )
    if not include_archived:
        stmt = stmt.where(Lead.exclusion_reason.is_distinct_from(RESET_REASON))
    return [lead for lead in session.scalars(stmt) if is_test(lead)]


# ---------------------------------------------------------------------------------------
# The console view
# ---------------------------------------------------------------------------------------
@dataclass
class View:
    lead: Lead
    conversation: Conversation | None
    state: dict[str, Any]
    answers: list[dict[str, Any]] = field(default_factory=list)
    missing_required: list[dict[str, str]] = field(default_factory=list)
    eligibility: list[dict[str, Any]] = field(default_factory=list)
    objections: list[dict[str, Any]] = field(default_factory=list)
    consents: list[dict[str, Any]] = field(default_factory=list)
    start: dict[str, Any] = field(default_factory=dict)


def view(session, lead_id: uuid.UUID) -> View:
    lead = get_test_lead(session, lead_id)
    conversation = latest_conversation(session, lead)
    state = dict(conversation.agent_state or {}) if conversation else {}
    setup, _ = conversation_service.build_setup(session, lead.programme_code, CHANNEL)
    known = conversation_service.load_known(session, lead.id)
    result = View(lead=lead, conversation=conversation, state=state, start=Start.of(lead).as_dict())

    rows = session.execute(
        select(QualificationAnswer, DataPoint, AnswerOption)
        .join(DataPoint, DataPoint.id == QualificationAnswer.data_point_id)
        .outerjoin(AnswerOption, AnswerOption.id == QualificationAnswer.answer_option_id)
        .where(QualificationAnswer.lead_id == lead.id, QualificationAnswer.is_current.is_(True))
        .order_by(DataPoint.sort_order, DataPoint.code)
    ).all()
    for answer, point, option in rows:
        info = setup.points.get(point.code)
        shown = known_value(info, known[point.code]) if info and point.code in known else None
        result.answers.append(
            {
                "data_point": point.code,
                "label": point.label,
                "dimension": point.dimension,
                "required": bool(info and info.required),
                "option": option.code if option else None,
                "value": shown or (option.label if option else None) or answer.value_text,
                "value_text": answer.value_text,
                "value_number": float(answer.value_number)
                if answer.value_number is not None
                else None,
                "source": answer.source,
                "confirmed": answer.source not in UNCONFIRMED_SOURCES,
                "confidence": float(answer.confidence) if answer.confidence is not None else None,
                "message_id": answer.source_message_id,
                "captured_at": answer.captured_at,
            }
        )
    for code in planner.required_open(setup, known):
        point = setup.points[code]
        result.missing_required.append({"data_point": code, "label": point.label})

    names = dict(session.execute(select(Programme.code, Programme.name)).all())
    for row in eligibility_service.current_results(session, lead.id):
        result.eligibility.append(_eligibility(row, names, lead.programme_code))

    if conversation is not None:
        for row in session.scalars(
            select(AiAnalysis)
            .where(
                AiAnalysis.conversation_id == conversation.id,
                AiAnalysis.extracted["source"].astext == "conversation_objection",
            )
            .order_by(AiAnalysis.id)
        ):
            data = row.extracted or {}
            result.objections.append(
                {
                    "kind": data.get("kind"),
                    "phrase": data.get("phrase"),
                    "detected_by": data.get("detected_by"),
                    "repeated": bool(data.get("repeated")),
                    "message_id": data.get("message_id"),
                    "at": row.created_at,
                }
            )
    for consent in session.scalars(
        select(ConsentRecord).where(ConsentRecord.lead_id == lead.id).order_by(ConsentRecord.id)
    ):
        result.consents.append(
            {
                "channel": consent.channel,
                "status": consent.status,
                "source": consent.source,
                "at": consent.recorded_at,
            }
        )
    return result


def _eligibility(row: EligibilityResult, names: dict[str, str], enquired: str | None) -> dict:
    return {
        "programme_code": row.programme_code,
        "programme_name": names.get(row.programme_code),
        "is_lead_programme": row.programme_code == enquired,
        "status": row.status,
        "checked_by": row.checked_by,
        "reasons": list(row.reasons or []),
        "checked_at": row.checked_at,
    }
