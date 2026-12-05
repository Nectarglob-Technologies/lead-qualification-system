"""Privacy (Part 4): a student's data on request, erasure, and keeping data only as long as
needed (India's DPDP Act 2023: access, correction and erasure; keep only what is needed).

    export_lead      everything LQA holds about one student (JSON), for an access request
    erase_lead       erasure request: personal data removed or blanked everywhere; the phone
                     and email stay ONLY on the do-not-contact list so the student is never
                     contacted again; the consent history and an audit row are kept as proof
    purge_old_data   (job, daily 03:00 IST) raw WhatsApp webhook bodies and email event
                     details older than RETENTION_RAW_DAYS are emptied; leads closed or
                     unresponsive for RETENTION_LEAD_DAYS are erased (0 = never, default)

Admins only. Nothing here sends a message.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import BadRequestError, NotFoundError
from app.models import (
    AiAnalysis,
    Assignment,
    Callback,
    ConsentRecord,
    Conversation,
    CrmHistory,
    Disposition,
    EmailEvent,
    Lead,
    LeadSourceRecord,
    Message,
    QualificationAnswer,
    WhatsAppIdentity,
    WhatsAppWebhookEvent,
)
from app.services import console_leads, lead_cleaning
from app.services.changes import audit

ERASED = "[erased]"
ERASE_PER_RUN = 200


def _now() -> datetime:
    return datetime.now(UTC)


def _iso(value) -> Any:
    return value.isoformat() if hasattr(value, "isoformat") else value


def _row(obj, *names: str) -> dict[str, Any]:
    return {n: _iso(getattr(obj, n)) for n in names}


def export_lead(session: Session, lead_id: uuid.UUID, actor) -> dict[str, Any]:
    lead = session.get(Lead, lead_id)
    if lead is None:
        raise NotFoundError("Lead not found.")
    data = {
        "lead": _row(
            lead,
            "id",
            "full_name",
            "first_name",
            "email",
            "phone_e164",
            "alt_phone_e164",
            "city",
            "state",
            "preferred_language",
            "lead_source",
            "enquiry_date",
            "course_enquired",
            "programme_code",
            "status",
            "current_tier",
            "current_score",
            "do_not_contact",
            "created_at",
            "ai_summary",
        ),  # fmt: skip
        "consents": [
            _row(c, "channel", "status", "recorded_at")
            for c in session.scalars(select(ConsentRecord).where(ConsentRecord.lead_id == lead.id))
        ],
        "answers": [
            _row(a, "data_point_id", "value_text", "value_number", "value_date", "source")
            for a in session.scalars(
                select(QualificationAnswer).where(QualificationAnswer.lead_id == lead.id)
            )
        ],
        "messages": [
            _row(m, "created_at", "direction", "sender", "content")
            for m in session.scalars(
                select(Message).where(Message.lead_id == lead.id).order_by(Message.id)
            )
        ],
        "outcomes": [
            _row(d, "created_at", "disposition", "notes")
            for d in session.scalars(select(Disposition).where(Disposition.lead_id == lead.id))
        ],
    }
    data["lead"]["current_score"] = (
        float(lead.current_score) if lead.current_score is not None else None
    )
    audit(session, "lead", lead.id, "export", actor, after={"reason": "data access request"})
    return data


def erase_lead(session: Session, lead_id: uuid.UUID, actor, *, reason: str) -> dict[str, int]:
    lead = session.get(Lead, lead_id, with_for_update=True)
    if lead is None:
        raise NotFoundError("Lead not found.")
    if lead.full_name == ERASED:
        raise BadRequestError("This lead has already been erased.")
    counts: dict[str, int] = {}
    if not console_leads.is_test(lead):
        for phone in {lead.phone_e164, lead.alt_phone_e164} - {None}:
            lead_cleaning.add_suppression(
                session, phone=phone, email=None, reason="erasure_request", actor=actor
            )
        if lead.email:
            lead_cleaning.add_suppression(
                session, phone=None, email=lead.email, reason="erasure_request", actor=actor
            )

    def run(name, statement):
        counts[name] = session.execute(statement).rowcount or 0

    run("messages", update(Message).where(Message.lead_id == lead.id)
        .values(content=ERASED, payload=None))  # fmt: skip
    run("answers", update(QualificationAnswer).where(QualificationAnswer.lead_id == lead.id)
        .values(value_text=None, value_number=None, value_date=None))  # fmt: skip
    run("analyses", update(AiAnalysis).where(AiAnalysis.lead_id == lead.id)
        .values(summary=None, extracted={}, objections=[]))  # fmt: skip
    run("outcome_notes", update(Disposition).where(Disposition.lead_id == lead.id)
        .values(notes=None))  # fmt: skip
    run("crm_history", delete(CrmHistory).where(CrmHistory.lead_id == lead.id))
    run("source_records", update(LeadSourceRecord).where(LeadSourceRecord.lead_id == lead.id)
        .values(raw=None, crm_lead_id=None))  # fmt: skip
    run("whatsapp_ids", delete(WhatsAppIdentity).where(WhatsAppIdentity.lead_id == lead.id))
    run("webhook_events", update(WhatsAppWebhookEvent)
        .where(WhatsAppWebhookEvent.lead_id == lead.id)
        .values(payload={}, whatsapp_user_id=None))  # fmt: skip
    run("email_events", update(EmailEvent).where(EmailEvent.lead_id == lead.id).values(detail={}))
    for chat in session.scalars(select(Conversation).where(Conversation.lead_id == lead.id)):
        state = dict(chat.agent_state or {})
        for key in ("notes", "misses", "handover", "eligibility", "translations", "human"):
            state.pop(key, None)
        chat.agent_state = state
        chat.status = "closed"
    session.execute(
        update(Callback).where(Callback.lead_id == lead.id, Callback.status == "pending")
        .values(status="cancelled")
    )  # fmt: skip
    session.execute(
        update(Assignment).where(Assignment.lead_id == lead.id, Assignment.status == "active")
        .values(status="completed")
    )  # fmt: skip
    lead.full_name = ERASED
    lead.first_name = None
    lead.email = None
    lead.phone_e164 = None
    lead.alt_phone_e164 = None
    lead.city = None
    lead.state = None
    lead.ai_summary = None
    lead.raw_import = None
    lead.crm_lead_id = None
    lead.do_not_contact = True
    lead.assigned_to = None
    lead.next_action_at = None
    if lead.status != "enrolled":
        lead.status = "closed"
        lead.close_reason = "erased"
    session.flush()
    audit(session, "lead", lead.id, "erase", actor, after={"reason": reason, **counts})
    return counts


def purge_old_data(session: Session, settings: Settings) -> dict[str, int]:
    now = _now()
    result: dict[str, int] = {}
    if settings.retention_raw_days > 0:
        cutoff = now - timedelta(days=settings.retention_raw_days)
        result["webhook_bodies"] = (
            session.execute(
                update(WhatsAppWebhookEvent)
                .where(
                    WhatsAppWebhookEvent.received_at < cutoff,
                    WhatsAppWebhookEvent.processing_status == "processed",
                    WhatsAppWebhookEvent.payload != {},
                )
                .values(payload={})
            ).rowcount
            or 0
        )
        result["email_event_details"] = (
            session.execute(
                update(EmailEvent)
                .where(EmailEvent.created_at < cutoff, EmailEvent.detail != {})
                .values(detail={})
            ).rowcount
            or 0
        )
    if settings.retention_lead_days > 0:
        cutoff = now - timedelta(days=settings.retention_lead_days)
        ids = session.scalars(
            select(Lead.id)
            .where(
                Lead.status.in_(("closed", "unresponsive")),
                Lead.updated_at < cutoff,
                Lead.full_name.is_distinct_from(ERASED),
            )
            .limit(ERASE_PER_RUN)
        ).all()
        for lead_id in ids:
            erase_lead(
                session, lead_id, None, reason=f"retention ({settings.retention_lead_days} days)"
            )
        result["leads_erased"] = len(ids)
    session.flush()
    return result
