"""Durable WhatsApp inbox and outbound delivery processing.

Inbound (process_queue / process_event): webhook rows from lq.whatsapp_webhook_event are
matched to a lead (known WhatsApp identity, else the exact phone number). A first-time sender
with a valid phone becomes a normal WhatsApp enquiry lead and continues through the production
qualification agent. Ambiguous matches are kept for review. A lead that opted out gets its
message saved with no reply.

Outbound (process_outbound), safe against double sends:
    1. claim: every check (consent, suppression, template approval, 24-hour window, not too
       late) runs, then the message is marked 'sending' and that is SAVED (committed)
    2. send: one provider call per message; the result is saved per message
    3. a message left in 'sending' (crash, lost answer) becomes failed "delivery unknown"
       after WHATSAPP_SENDING_TIMEOUT_MINUTES (sweep_stuck) and is never sent again
Only a certain "not sent" (refused before the network call, or an HTTP 4xx from Meta) is
retried or cancelled; anything unclear fails closed.

process_outbound commits (it is a send boundary); the other functions only flush.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.errors import AppError, BadRequestError, NotFoundError
from app.integrations.whatsapp import interactive
from app.integrations.whatsapp.errors import WhatsAppError
from app.models import (
    ConsentRecord,
    Conversation,
    Lead,
    Message,
    MessageTemplate,
    Touchpoint,
    WhatsAppIdentity,
    WhatsAppWebhookEvent,
)
from app.models.enums import (
    ConsentChannel,
    ConsentStatus,
    ContentType,
    ConversationChannel,
    ConversationStatus,
    Direction,
    MessageSender,
)
from app.services import console_leads, conversation_service, lead_cleaning, optin_service
from app.services.agent.replies import phrase
from app.services.changes import audit
from app.services.lead_parsing import parse_lead_phone

logger = logging.getLogger("app.whatsapp")
MAX_ATTEMPTS = 8
MAX_RATE_LIMIT_RETRIES = 5
PROVIDER = "whatsapp_cloud"
PRIVATE_KEYS = ("text", "from_number", "recipient_number")

# Codes of inbound problems that a person must look at (shown by review_events)
UNKNOWN_SENDER = "unknown_sender"
AMBIGUOUS_SENDER = "ambiguous_sender"
REVIEW_CODES = (UNKNOWN_SENDER, AMBIGUOUS_SENDER)

DEFAULTS = {
    "whatsapp_max_queue_minutes": 10,
    "whatsapp_sending_timeout_minutes": 10,
    "whatsapp_review_days": 7,
}


class PermanentEventError(Exception):
    """An inbound event that retrying will not fix; kept with a code for review."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _now() -> datetime:
    return datetime.now(UTC)


def _setting(settings, name: str) -> int:
    return getattr(settings, name, None) or DEFAULTS[name]


def _e164(value: str | None) -> str | None:
    """Meta sends wa_id as digits with the country code (919876543210) -> +919876543210."""
    if not value:
        return None
    digits = "".join(c for c in value if c.isdigit())
    return "+" + digits if digits else None


# ---------------------------------------------------------------------------------------
# Inbound
# ---------------------------------------------------------------------------------------
def _timestamp(data: dict[str, Any]) -> datetime:
    try:
        return datetime.fromisoformat(data["timestamp"])
    except (KeyError, TypeError, ValueError) as error:  # unreadable: retrying will not fix it
        raise PermanentEventError("bad_event", "missing or invalid timestamp") from error


def _usable(lead: Lead | None) -> bool:
    return lead is not None and lead.merged_into_lead_id is None and not console_leads.is_test(lead)


def _resolve_lead(session: Session, event: WhatsAppWebhookEvent) -> Lead:
    if event.whatsapp_user_id:
        identity = session.scalar(
            select(WhatsAppIdentity).where(
                WhatsAppIdentity.business_account_id == event.business_account_id,
                WhatsAppIdentity.whatsapp_user_id == event.whatsapp_user_id,
            )
        )
        if identity:
            lead = session.get(Lead, identity.lead_id)
            if _usable(lead):
                return lead
    number = _e164((event.payload or {}).get("from_number"))
    parsed_number = parse_lead_phone(number)
    if not parsed_number.valid:
        raise PermanentEventError(UNKNOWN_SENDER, "The message has no phone number we can match")
    number = parsed_number.e164
    candidates = [
        lead
        for lead in session.scalars(
            select(Lead)
            .where(or_(Lead.phone_e164 == number, Lead.alt_phone_e164 == number))
            .limit(5)
        )
        if _usable(lead)
    ]
    if not candidates:
        lead = _lead_from_email_ref(session, event, number)
        if lead is not None:
            return lead
        # A first inbound WhatsApp message is a real enquiry. Keep it as a normal lead so
        # the qualification conversation, message history, scoring and routing all use LQA's
        # production records rather than the isolated Test Console records.
        lead = Lead(
            full_name="WhatsApp enquiry",
            first_name="WhatsApp enquiry",
            phone_e164=number,
            lead_source="whatsapp",
            status="new",
            raw_import={"intake": "whatsapp_inbound"},
        )
        session.add(lead)
        session.flush()
        event.lead_id = lead.id
        audit(
            session,
            "lead",
            lead.id,
            "create_whatsapp_enquiry",
            None,
            after={"lead_source": "whatsapp", "phone_e164": number},
        )
        return lead
    if len(candidates) > 1:
        raise PermanentEventError(
            AMBIGUOUS_SENDER, f"{len(candidates)} leads have this WhatsApp number"
        )
    return candidates[0]


def _lead_from_email_ref(session: Session, event: WhatsAppWebhookEvent, number: str):
    """Email Phase A: the "Chat on WhatsApp" button types "(ref K7Q2X9)". Used ONLY when the
    number matches no lead: the reference code finds the lead. A lead with no phone (an
    email-only lead) takes the number as its main phone, so replies and later outreach reach
    it; a lead that has a phone keeps it and takes the number as its second number when that
    is empty. Both audited. Every other case is unchanged."""
    from app.integrations.email import links
    from app.services import email_service

    lead = email_service.lead_for_ref(session, links.ref_in_text((event.payload or {}).get("text")))
    if lead is None:
        return None
    if not lead.phone_e164:
        lead.phone_e164 = number
        audit(
            session,
            "lead",
            lead.id,
            "whatsapp_number_from_email_ref",
            None,
            before={"phone_e164": None},
            after={"phone_e164": number},
        )
    elif not lead.alt_phone_e164 and lead.phone_e164 != number:
        lead.alt_phone_e164 = number
        audit(
            session,
            "lead",
            lead.id,
            "whatsapp_number_from_email_ref",
            None,
            before={"alt_phone_e164": None},
            after={"alt_phone_e164": number},
        )
    return lead


def _remember_identity(session, event, lead, received_at) -> None:
    if not event.whatsapp_user_id:
        return
    identity = session.scalar(
        select(WhatsAppIdentity).where(
            WhatsAppIdentity.business_account_id == event.business_account_id,
            WhatsAppIdentity.whatsapp_user_id == event.whatsapp_user_id,
        )
    )
    if identity is None:
        identity = WhatsAppIdentity(
            lead_id=lead.id,
            business_account_id=event.business_account_id,
            whatsapp_user_id=event.whatsapp_user_id,
        )
        session.add(identity)
    elif identity.lead_id != lead.id:
        identity.lead_id = lead.id  # the old lead was merged or is a test copy
    identity.last_seen_at = max(filter(None, (identity.last_seen_at, received_at)))


def _latest_conversation(session, lead, *, open_only: bool) -> Conversation | None:
    query = select(Conversation).where(
        Conversation.lead_id == lead.id, Conversation.channel == ConversationChannel.WHATSAPP
    )
    if open_only:
        query = query.where(Conversation.status == ConversationStatus.OPEN)
    return session.scalar(query.order_by(Conversation.id.desc()).limit(1).with_for_update())


def _numbered_options(session, conversation) -> list[str]:
    """The options of the agent's last message, when it was sent as a numbered text."""
    last = session.scalar(
        select(Message)
        .where(
            Message.conversation_id == conversation.id,
            Message.direction == Direction.OUTBOUND,
        )
        .order_by(Message.id.desc())
        .limit(1)
    )
    return list(((last.payload or {}).get("whatsapp") or {}).get("numbered") or []) if last else []


def _save_without_reply(session, lead, event, touchpoint, text, received_at) -> Message:
    """An opted-out / suppressed lead wrote: keep the message for the counsellor, no reply."""
    conversation = _latest_conversation(session, lead, open_only=False)
    if conversation is None:
        conversation = Conversation(
            lead_id=lead.id,
            channel=ConversationChannel.WHATSAPP,
            status=ConversationStatus.CLOSED,
            agent_state={},
        )
        session.add(conversation)
        session.flush()
    message = Message(
        conversation_id=conversation.id,
        lead_id=lead.id,
        touchpoint_id=touchpoint.id,
        direction=Direction.INBOUND,
        sender=MessageSender.STUDENT,
        content_type=ContentType.TEXT,
        content=text,
        payload={"note": "lead opted out or is suppressed: saved, not answered"},
        created_at=received_at,
    )
    session.add(message)
    conversation.last_message_at = max(filter(None, (conversation.last_message_at, received_at)))
    lead.last_inbound_at = max(filter(None, (lead.last_inbound_at, received_at)))
    session.flush()
    return message


def _start_again(session, lead, touchpoint, text, received_at) -> int:
    """START after the student's own STOP: WhatsApp consent back, one confirmation queued."""
    previous = _latest_conversation(session, lead, open_only=False)
    language = ((previous.agent_state or {}).get("language") if previous else None) or "en"
    conversation = Conversation(
        lead_id=lead.id,
        channel=ConversationChannel.WHATSAPP,
        status=ConversationStatus.OPEN,
        agent_state={},
    )
    session.add(conversation)
    session.flush()
    inbound = Message(
        conversation_id=conversation.id,
        lead_id=lead.id,
        touchpoint_id=touchpoint.id,
        direction=Direction.INBOUND,
        sender=MessageSender.STUDENT,
        content_type=ContentType.TEXT,
        content=text,
        payload={"note": "START: WhatsApp consent given again"},
        created_at=received_at,
    )
    session.add(inbound)
    session.flush()
    optin_service.apply_start(
        session,
        lead,
        evidence={
            "conversation_id": conversation.id,
            "message_id": inbound.id,
            "channel": ConversationChannel.WHATSAPP,
            "matched": (text or "").strip()[:40],
        },
    )
    reply = Touchpoint(
        lead_id=lead.id,
        channel=ConversationChannel.WHATSAPP,
        direction=Direction.OUTBOUND,
        provider=PROVIDER,
        status="queued",
    )
    session.add(reply)
    session.flush()
    session.add(
        Message(
            conversation_id=conversation.id,
            lead_id=lead.id,
            direction=Direction.OUTBOUND,
            sender=MessageSender.AGENT,
            content_type=ContentType.TEXT,
            content=phrase("start_again", language),
            language=language,
            touchpoint_id=reply.id,
        )
    )
    now = received_at or datetime.now(UTC)
    conversation.last_message_at = now
    conversation.service_window_ends_at = now + conversation_service.WHATSAPP_WINDOW
    lead.last_inbound_at = max(filter(None, (lead.last_inbound_at, now)))
    session.flush()
    return inbound.id


def _process_incoming(
    session: Session, event: WhatsAppWebhookEvent, *, settings, gateway=None
) -> None:
    lead = _resolve_lead(session, event)
    data = event.payload or {}
    received_at = _timestamp(data)
    _remember_identity(session, event, lead, received_at)

    touchpoint = Touchpoint(
        lead_id=lead.id,
        channel=ConversationChannel.WHATSAPP,
        direction=Direction.INBOUND,
        provider=PROVIDER,
        provider_message_id=event.provider_message_id,
        status="replied",
        created_at=received_at,
    )
    session.add(touchpoint)
    session.flush()
    text = data.get("text") or f"[{data.get('message_type', 'unsupported')} WhatsApp message]"
    event.lead_id = lead.id
    event.touchpoint_id = touchpoint.id

    if lead.do_not_contact or lead_cleaning.suppressed(session, lead):
        if optin_service.is_start_keyword(data.get("text")):
            refusal = optin_service.start_refusal(session, lead)
            if refusal is None:
                event.message_id = _start_again(session, lead, touchpoint, text, received_at)
                event.payload = {**data, "outcome": "start_again"}
                return
            message = _save_without_reply(session, lead, event, touchpoint, text, received_at)
            message.payload = {
                "note": "student sent START; an admin must lift the opt-out",
                "start_request": optin_service.NEEDS_ADMIN,
                "refused": refusal,
            }
            audit(
                session,
                "lead",
                lead.id,
                "start_refused",
                None,
                after={"message_id": message.id, "reason": refusal},
            )
            event.message_id = message.id
            event.payload = {**data, "outcome": "saved_no_reply_start_needs_admin"}
            return
        event.message_id = _save_without_reply(
            session, lead, event, touchpoint, text, received_at
        ).id
        event.payload = {**data, "outcome": "saved_no_reply_opted_out"}
        return

    conversation = _latest_conversation(session, lead, open_only=True)
    if conversation is None:
        # First message, or the last chat is closed: a new chat; known answers are kept
        # (load_known reads the lead's answers), so nothing is asked twice.
        conversation = Conversation(
            lead_id=lead.id,
            channel=ConversationChannel.WHATSAPP,
            status=ConversationStatus.OPEN,
            agent_state={},
        )
        session.add(conversation)
        session.flush()

    quick_reply = data.get("quick_reply_id") or interactive.option_for_number(
        data.get("text"), _numbered_options(session, conversation)
    )
    try:
        outcome = conversation_service.post_message(
            session,
            conversation.id,
            text,
            quick_reply=quick_reply,
            settings=settings,
            gateway=gateway,
            touchpoint_id=touchpoint.id,
            received_at=received_at,
        )
    except AppError as error:  # the conversation refused it: retrying will not help
        raise PermanentEventError("conversation_refused", error.message) from error
    event.message_id = outcome.inbound.id if outcome.inbound else None
    # Hot leads and explicit handovers are assigned in this webhook transaction. This keeps
    # live chatbot intake automatic while the periodic routing job remains the retry path.
    from app.core.config import get_settings
    from app.services import routing_service

    routing_service.route_leads(session, [lead.id], settings=settings or get_settings())


def _process_status(session: Session, event: WhatsAppWebhookEvent) -> None:
    payload = event.payload or {}
    touchpoint = session.scalar(
        select(Touchpoint)
        .where(
            Touchpoint.provider == PROVIDER,
            Touchpoint.provider_message_id == event.provider_message_id,
        )
        .with_for_update()
    )
    if touchpoint is None:
        # A status can arrive before the sender worker saves the response. Retry it later.
        raise RuntimeError("WhatsApp delivery status is waiting for its outgoing message record")
    stamp = _timestamp(payload)
    status = payload.get("status")
    event.lead_id = touchpoint.lead_id
    event.touchpoint_id = touchpoint.id
    if status in {"sent", "delivered", "read"}:
        rank = {"queued": 0, "sending": 0, "sent": 1, "delivered": 2, "read": 3}
        if rank.get(status, 0) > rank.get(touchpoint.status, 0):
            touchpoint.status = status
        attr = {"sent": "sent_at", "delivered": "delivered_at", "read": "read_at"}[status]
        old = getattr(touchpoint, attr)
        setattr(touchpoint, attr, max(filter(None, (old, stamp))))
    elif status == "failed":
        if touchpoint.status not in {"delivered", "read"}:
            touchpoint.status = "failed"
            touchpoint.failed_at = max(filter(None, (touchpoint.failed_at, stamp)))
            touchpoint.error = "Meta reported delivery failure" + (
                ": " + ",".join(payload.get("error_codes", []))
                if payload.get("error_codes")
                else ""
            )
    else:
        raise PermanentEventError("unknown_status", f"Unknown WhatsApp delivery status {status!r}")


def _private_removed(payload: dict[str, Any] | None) -> dict[str, Any]:
    return {k: v for k, v in (payload or {}).items() if k not in PRIVATE_KEYS}


def _fail_permanently(event: WhatsAppWebhookEvent, problem: PermanentEventError) -> None:
    """Never retried. Unknown / ambiguous senders keep their text and number for review
    (removed after WHATSAPP_REVIEW_DAYS by purge_review); other problems drop them now."""
    event.processing_status = "failed"
    event.locked_until = None
    event.next_attempt_at = None
    event.last_error = f"{problem.code}: {problem.message}"
    if problem.code not in REVIEW_CODES:
        event.payload = _private_removed(event.payload)
    logger.warning("WhatsApp event %s not processed (%s)", event.id, problem.code)


def process_event(session: Session, event: WhatsAppWebhookEvent, *, settings, gateway=None) -> None:
    event.attempt_count += 1
    event.processing_status = "processing"
    event.locked_until = _now() + timedelta(minutes=2)
    session.flush()
    try:
        with session.begin_nested():
            if event.event_type == "incoming_message":
                _process_incoming(session, event, settings=settings, gateway=gateway)
            else:
                _process_status(session, event)
    except PermanentEventError as problem:
        _fail_permanently(event, problem)
        return
    except Exception as exc:  # noqa: BLE001 - retried with backoff, details never logged
        event.last_error = f"retry: {type(exc).__name__} while processing the event"
        event.locked_until = None
        if event.attempt_count >= MAX_ATTEMPTS:
            event.processing_status = "failed"
            event.payload = _private_removed(event.payload)
        else:
            event.processing_status = "retry"
            event.next_attempt_at = _now() + timedelta(
                seconds=min(30 * 2 ** (event.attempt_count - 1), 3600)
            )
        logger.warning("WhatsApp event %s failed (%s)", event.id, type(exc).__name__)
        return
    event.processing_status = "processed"
    event.processed_at = _now()
    event.last_error = None
    event.next_attempt_at = None
    # Keep event bookkeeping useful without retaining duplicate message text or phone data.
    event.payload = _private_removed(event.payload)


def process_queue(session: Session, *, settings, gateway=None, limit: int = 100) -> int:
    now = _now()
    events = session.scalars(
        select(WhatsAppWebhookEvent)
        .where(
            or_(
                WhatsAppWebhookEvent.processing_status == "received",
                (WhatsAppWebhookEvent.processing_status == "retry")
                & (WhatsAppWebhookEvent.next_attempt_at <= now),
                (WhatsAppWebhookEvent.processing_status == "processing")
                & (WhatsAppWebhookEvent.locked_until <= now),
            )
        )
        .order_by(WhatsAppWebhookEvent.received_at)
        .limit(limit)
        .with_for_update(skip_locked=True)
    ).all()
    for event in events:
        process_event(session, event, settings=settings, gateway=gateway)
    return len(events)


# ---------------------------------------------------------------------------------------
# Review of unmatched senders
# ---------------------------------------------------------------------------------------
def _review_filter():
    return or_(*(WhatsAppWebhookEvent.last_error.startswith(code + ":") for code in REVIEW_CODES))


def review_events(session: Session, limit: int = 100) -> list[WhatsAppWebhookEvent]:
    """Inbound messages that matched no lead (or several), newest first."""
    return list(
        session.scalars(
            select(WhatsAppWebhookEvent)
            .where(
                WhatsAppWebhookEvent.event_type == "incoming_message",
                WhatsAppWebhookEvent.processing_status == "failed",
                _review_filter(),
            )
            .order_by(WhatsAppWebhookEvent.received_at.desc(), WhatsAppWebhookEvent.id.desc())
            .limit(limit)
        )
    )


def retry_event(session: Session, event_id: int) -> WhatsAppWebhookEvent:
    """Process an unmatched message again (e.g. after the number was added to a lead)."""
    event = session.get(WhatsAppWebhookEvent, event_id, with_for_update=True)
    if event is None or event.event_type != "incoming_message":
        raise NotFoundError("WhatsApp message not found.")
    if event.processing_status != "failed" or not any(
        (event.last_error or "").startswith(code + ":") for code in REVIEW_CODES
    ):
        raise BadRequestError("Only messages waiting for review can be processed again.")
    if not (event.payload or {}).get("from_number"):
        raise BadRequestError("This message's details were already removed; it cannot be retried.")
    event.processing_status = "received"
    event.attempt_count = 0
    event.last_error = None
    event.next_attempt_at = None
    event.locked_until = None
    session.flush()
    return event


def purge_review(session: Session, *, settings, now: datetime | None = None) -> int:
    """Remove the text and number of review rows older than WHATSAPP_REVIEW_DAYS."""
    cutoff = (now or _now()) - timedelta(days=_setting(settings, "whatsapp_review_days"))
    rows = session.scalars(
        select(WhatsAppWebhookEvent).where(
            WhatsAppWebhookEvent.processing_status == "failed",
            WhatsAppWebhookEvent.received_at < cutoff,
            _review_filter(),
        )
    ).all()
    count = 0
    for event in rows:
        if any(key in (event.payload or {}) for key in PRIVATE_KEYS):
            event.payload = _private_removed(event.payload)
            count += 1
    session.flush()
    return count


# ---------------------------------------------------------------------------------------
# Outbound
# ---------------------------------------------------------------------------------------
@dataclass
class _Planned:
    touchpoint_id: int
    message_id: int
    lead_id: uuid.UUID
    recipient: str
    kind: str  # template | interactive | text
    text: str | None = None
    interactive: dict[str, Any] | None = None
    template_name: str | None = None
    language: str | None = None
    components: list[dict[str, Any]] | None = None


def _cancel(touchpoint: Touchpoint, reason: str) -> None:
    touchpoint.status = "cancelled"
    touchpoint.error = reason


def _has_consent(session: Session, lead_id: uuid.UUID) -> bool:
    records = session.scalars(
        select(ConsentRecord)
        .where(
            ConsentRecord.lead_id == lead_id,
            ConsentRecord.channel.in_([ConsentChannel.WHATSAPP, ConsentChannel.ALL]),
        )
        .order_by(ConsentRecord.recorded_at.desc(), ConsentRecord.id.desc())
    ).all()
    return bool(records and records[0].status == ConsentStatus.GRANTED)


def _whatsapp_consent_withdrawn(session: Session, lead_id: uuid.UUID) -> bool:
    latest = session.scalar(
        select(ConsentRecord.status)
        .where(
            ConsentRecord.lead_id == lead_id,
            ConsentRecord.channel.in_([ConsentChannel.WHATSAPP, ConsentChannel.ALL]),
        )
        .order_by(ConsentRecord.recorded_at.desc(), ConsentRecord.id.desc())
        .limit(1)
    )
    return latest == ConsentStatus.WITHDRAWN


def sweep_stuck(session: Session, *, settings, now: datetime | None = None) -> int:
    """'sending' for too long (worker crashed / answer lost): failed, delivery unknown."""
    now = now or _now()
    cutoff = now - timedelta(minutes=_setting(settings, "whatsapp_sending_timeout_minutes"))
    rows = session.scalars(
        select(Touchpoint)
        .where(
            Touchpoint.provider == PROVIDER,
            Touchpoint.status == "sending",
            Touchpoint.claimed_at < cutoff,
        )
        .with_for_update(skip_locked=True)
    ).all()
    for touchpoint in rows:
        touchpoint.status = "failed"
        touchpoint.failed_at = now
        touchpoint.error = (
            "Delivery unknown: the worker stopped while sending. Check WhatsApp before "
            "sending again; it will not be resent automatically."
        )
    session.flush()
    return len(rows)


def _plan(session, touchpoint, *, now, max_queue) -> _Planned | None:
    """Every check before a send; None = cancelled (with the reason on the touchpoint)."""
    message = session.scalar(select(Message).where(Message.touchpoint_id == touchpoint.id))
    conversation = session.get(Conversation, message.conversation_id) if message else None
    lead = session.get(Lead, touchpoint.lead_id)
    if not message or not conversation or not lead or lead.do_not_contact:
        _cancel(touchpoint, "Message is no longer eligible for delivery")
        return None
    if console_leads.is_test(lead):
        _cancel(touchpoint, "Test console leads are never sent")
        return None
    waiting_since = touchpoint.scheduled_at or touchpoint.created_at
    if waiting_since and waiting_since < now - max_queue:
        minutes = int(max_queue.total_seconds() // 60)
        _cancel(touchpoint, f"Waited more than {minutes} minutes in the queue; not sent late")
        return None
    if lead_cleaning.suppressed(session, lead):
        _cancel(touchpoint, "Lead is on the suppression list")
        return None
    if _whatsapp_consent_withdrawn(session, lead.id):
        _cancel(touchpoint, "WhatsApp consent has been withdrawn")
        return None
    base = {
        "touchpoint_id": touchpoint.id,
        "message_id": message.id,
        "lead_id": lead.id,
        # The main phone; a lead with only a second number (saved by an older version from
        # the email chat link) is still reached on that one
        "recipient": lead.phone_e164 or lead.alt_phone_e164 or "",
    }
    if message.content_type == "template":
        template = session.get(MessageTemplate, touchpoint.template_id)
        if not _has_consent(session, lead.id):
            _cancel(touchpoint, "WhatsApp consent is not currently granted")
            return None
        if (
            template is None
            or not template.is_active
            or template.approval_status != "approved"
            or not template.provider_template_name
        ):
            _cancel(touchpoint, "WhatsApp template is no longer approved and active")
            return None
        return _Planned(
            **base,
            kind="template",
            template_name=template.provider_template_name,
            language=template.language,
            components=list((message.payload or {}).get("components", [])),
        )
    if not conversation.service_window_ends_at or conversation.service_window_ends_at <= now:
        _cancel(touchpoint, "WhatsApp 24-hour service window is closed")
        return None
    payload = dict(message.payload or {})
    out = interactive.build(message.content or "", payload.get("quick_replies"))
    payload["whatsapp"] = {"kind": out.kind, "numbered": list(out.numbered)}
    message.payload = payload
    if out.interactive is not None:
        return _Planned(**base, kind="interactive", interactive=out.interactive)
    return _Planned(**base, kind="text", text=out.text)


def _call(transport, plan: _Planned):
    if plan.kind == "template":
        return transport.send_template(
            plan.recipient, plan.template_name, plan.language, components=plan.components or []
        )
    if plan.kind == "interactive":
        return transport.send_interactive(plan.recipient, plan.interactive)
    return transport.send_text(plan.recipient, plan.text or "")


def _record_failure(touchpoint: Touchpoint, error: Exception, now: datetime) -> None:
    if isinstance(error, WhatsAppError) and error.not_sent:
        if error.status == 429 and touchpoint.attempt_no < MAX_RATE_LIMIT_RETRIES:
            # Meta did not accept it (rate limit): safe to queue again a little later
            touchpoint.status = "queued"
            touchpoint.claimed_at = None
            touchpoint.attempt_no += 1
            touchpoint.scheduled_at = now + timedelta(
                seconds=min(60 * 2 ** (touchpoint.attempt_no - 2), 900)
            )
            touchpoint.error = f"Rate limited by Meta; retry {touchpoint.attempt_no}"
        elif error.kind == "not_allowed":
            _cancel(touchpoint, str(error))
        else:
            touchpoint.status = "failed"
            touchpoint.failed_at = now
            touchpoint.error = f"Not sent: {error}"
        return
    # Timeout, lost connection, 5xx, unreadable answer or an unexpected error: Meta may have
    # accepted it, so it is never sent again automatically.
    touchpoint.status = "failed"
    touchpoint.failed_at = now
    reason = str(error) if isinstance(error, WhatsAppError) else type(error).__name__
    touchpoint.error = f"Delivery unknown ({reason}). Check WhatsApp before sending again."


def process_outbound(session: Session, transport, *, settings, limit: int = 50) -> int:
    """Send queued WhatsApp messages safely (see the module text). Commits."""
    now = _now()
    max_queue = timedelta(minutes=_setting(settings, "whatsapp_max_queue_minutes"))
    sweep_stuck(session, settings=settings, now=now)

    rows = session.scalars(
        select(Touchpoint)
        .where(
            Touchpoint.provider == PROVIDER,
            Touchpoint.direction == Direction.OUTBOUND,
            Touchpoint.status == "queued",
            or_(Touchpoint.scheduled_at.is_(None), Touchpoint.scheduled_at <= now),
        )
        .order_by(Touchpoint.id)
        .limit(limit)
        .with_for_update(skip_locked=True)
    ).all()
    plans: list[_Planned] = []
    for touchpoint in rows:
        plan = _plan(session, touchpoint, now=now, max_queue=max_queue)
        if plan is None:
            continue
        touchpoint.status = "sending"
        touchpoint.claimed_at = now
        touchpoint.error = None
        plans.append(plan)
    session.commit()  # 1. claimed: from here on, a crash can never cause a second send

    sent = 0
    for plan in plans:
        touchpoint = session.get(Touchpoint, plan.touchpoint_id)
        try:
            result = _call(transport, plan)
        except Exception as error:  # noqa: BLE001 - every outcome is recorded on the row
            _record_failure(touchpoint, error, _now())
            if not isinstance(error, WhatsAppError):
                logger.warning("WhatsApp send %s: %s", plan.touchpoint_id, type(error).__name__)
            session.commit()
            continue
        touchpoint.provider_message_id = result.provider_message_id
        touchpoint.status = "sent"
        touchpoint.sent_at = _now()
        lead = session.get(Lead, plan.lead_id)
        lead.last_outbound_at = max(filter(None, (lead.last_outbound_at, touchpoint.sent_at)))
        session.commit()  # 2. saved per message
        sent += 1
    return sent
