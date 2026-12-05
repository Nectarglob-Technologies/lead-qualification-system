"""Email Phase A: invitation emails through Outlook, clicks, opens, bounces, replies,
unsubscribe.

    queue_invitation  an admin / manager asks for an invitation: every check runs now (so the
                      person sees the reason at once), the email is rendered and QUEUED
                      (touchpoint provider graph_email). Nothing is sent here.
    process_outbound  the worker sends, safe against double sends (same rule as WhatsApp):
                        1. claim: checks again (+ daily limit, not too late), mark 'sending',
                           SAVE (commit)
                        2. create the draft (nothing is sent yet), then send it; each result
                           saved on its own
                        3. a 'sending' left too long -> failed "delivery unknown", never resent
    check_mailbox     reads ONLY the EMAIL_READ_FOLDER folder (default LQA), from where the last
                      check stopped. Only messages whose subject carries "[<tag> #<ref>]" of a
                      lead are used: bounces mark the address invalid, replies are saved for the
                      counsellor (the agent does not answer email until Phase B). Everything else
                      is skipped and never saved. Nothing in the mailbox is changed.
    record_click / record_open / confirm_unsubscribe   the public link pages (/e/...)

Unsubscribe is email-only: it records email consent as withdrawn. It does not add the address
to the suppression list, because that list stops every channel (WhatsApp too).

process_outbound and check_mailbox commit (they are send / read boundaries); the rest flush.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import BadRequestError, NotFoundError
from app.integrations.email import links, mailbox, render
from app.integrations.email.errors import EmailError
from app.integrations.email.graph import item_from_graph
from app.models import (
    ConsentRecord,
    Conversation,
    EmailEvent,
    Lead,
    LeadContactCheck,
    MailboxSync,
    Message,
    MessageTemplate,
    Touchpoint,
)
from app.models.enums import (
    ConsentChannel,
    ConsentStatus,
    ContentType,
    ConversationChannel,
    ConversationStatus,
    Direction,
    MessageSender,
    ScoreTrigger,
)
from app.services import console_leads, lead_cleaning, scoring_service
from app.services.changes import audit

logger = logging.getLogger("app.email")
PROVIDER = "graph_email"
MAX_RATE_LIMIT_RETRIES = 5
RESEND_GUARD = timedelta(hours=24)  # the same template to the same lead at most once a day
# Clicks by these are link checkers / previews, not the student (lower-case substrings)
BOT_AGENTS = (
    "bot", "crawler", "spider", "preview", "scanner", "safelinks", "safe links", "proofpoint",
    "mimecast", "barracuda", "headless", "python-requests", "curl/", "wget", "go-http-client",
    "microsoft office", "ms-office", "outlook-ios", "skypeuripreview",
)  # fmt: skip


def _now() -> datetime:
    return datetime.now(UTC)


def _secret(settings: Settings) -> str:
    return settings.email_link_secret.get_secret_value()


# ---------------------------------------------------------------------------------------
# Checks shared by queueing and sending
# ---------------------------------------------------------------------------------------
def _latest_consent(session: Session, lead_id: uuid.UUID) -> str | None:
    return session.scalar(
        select(ConsentRecord.status)
        .where(
            ConsentRecord.lead_id == lead_id,
            ConsentRecord.channel.in_([ConsentChannel.EMAIL, ConsentChannel.ALL]),
        )
        .order_by(ConsentRecord.recorded_at.desc(), ConsentRecord.id.desc())
        .limit(1)
    )


def _email_invalid(session: Session, lead: Lead) -> bool:
    check = session.get(LeadContactCheck, lead.id)
    return bool(check is not None and check.email_valid is False)


def lead_problem(session: Session, lead: Lead) -> str | None:
    """Why this lead can't get an email now (None = it can)."""
    if console_leads.is_test(lead):
        return "Test console leads are never emailed"
    if lead.merged_into_lead_id:
        return "This lead was merged into another lead"
    if not lead.email:
        return "The lead has no email address"
    if lead.do_not_contact:
        return "The lead asked not to be contacted"
    if _email_invalid(session, lead):
        return "The email address is marked invalid (it bounced or failed the checks)"
    if lead_cleaning.suppressed(session, lead):
        return "The lead is on the suppression list"
    consent = _latest_consent(session, lead.id)
    if consent == ConsentStatus.WITHDRAWN:
        return "Email consent was withdrawn (unsubscribed)"
    if consent != ConsentStatus.GRANTED:
        return "Email consent is not recorded: record it on the lead first"
    return None


# ---------------------------------------------------------------------------------------
# Queueing an invitation
# ---------------------------------------------------------------------------------------
@dataclass
class Queued:
    conversation: Conversation
    message: Message
    touchpoint: Touchpoint


def _template(session: Session, code: str) -> MessageTemplate:
    template = session.scalar(
        select(MessageTemplate)
        .where(
            MessageTemplate.code == code,
            MessageTemplate.channel == "email",
            MessageTemplate.approval_status == "approved",
            MessageTemplate.is_active.is_(True),
        )
        .order_by(MessageTemplate.id.desc())
        .limit(1)
    )
    if template is None:
        raise BadRequestError(f"No approved, active email template with code {code!r}.")
    unknown = render.unknown_variables(template.subject, template.body)
    if unknown:
        raise BadRequestError(
            "The template uses variables email does not fill: " + ", ".join(unknown)
        )
    return template


def queue_invitation(
    session: Session, lead_id: uuid.UUID, template_code: str, *, settings: Settings, actor=None
) -> Queued:
    if not settings.email_enabled:
        raise BadRequestError("Email is disabled (EMAIL_ENABLED=false).")
    problems = settings.email_config_problems()
    if problems:
        raise BadRequestError("Email is not set up: " + "; ".join(problems))
    if not "".join(c for c in settings.whatsapp_display_number if c.isdigit()):
        raise BadRequestError("WHATSAPP_DISPLAY_NUMBER is not set (needed for the chat button).")
    lead = session.get(Lead, lead_id, with_for_update=True)
    if lead is None:
        raise NotFoundError("Lead not found.")
    problem = lead_problem(session, lead)
    if problem:
        raise BadRequestError(problem + ".")
    template = _template(session, template_code)
    recent = session.scalar(
        select(Touchpoint.id).where(
            Touchpoint.lead_id == lead.id,
            Touchpoint.provider == PROVIDER,
            Touchpoint.template_id == template.id,
            Touchpoint.status.in_(["queued", "sending", "sent", "clicked", "replied"]),
            Touchpoint.created_at >= _now() - RESEND_GUARD,
        )
    )
    if recent:
        raise BadRequestError("This invitation was already sent to this lead in the last 24 hours.")

    conversation = Conversation(
        lead_id=lead.id,
        channel=ConversationChannel.EMAIL,
        status=ConversationStatus.OPEN,
        agent_state={},
    )
    session.add(conversation)
    touchpoint = Touchpoint(
        lead_id=lead.id,
        channel=ConversationChannel.EMAIL,
        direction=Direction.OUTBOUND,
        template_id=template.id,
        provider=PROVIDER,
        status="queued",
    )
    session.add(touchpoint)
    session.flush()

    secret = _secret(settings)
    base = settings.email_public_base_url
    ref = links.ref_code(secret, lead.id)
    target = links.whatsapp_link(settings.whatsapp_display_number, ref)
    programme = (lead.programme.name if lead.programme else lead.course_enquired) or "course"
    rendered = render.render(
        subject=template.subject or "",
        body=template.body,
        tag=settings.email_subject_tag,
        ref=ref,
        first_name=lead.first_name or ((lead.full_name or "").split() or ["there"])[0],
        programme=programme,
        chat_href=links.url(base, "click", links.make_token(secret, touchpoint.id, "click", 0)),
        chat_target=target,
        unsubscribe_href=links.url(
            base, "unsubscribe", links.make_token(secret, touchpoint.id, "unsubscribe")
        ),
        open_href=links.url(base, "open", links.make_token(secret, touchpoint.id, "open")),
        sender_name=settings.email_from_name,
    )
    message = Message(
        conversation_id=conversation.id,
        lead_id=lead.id,
        touchpoint_id=touchpoint.id,
        direction=Direction.OUTBOUND,
        sender=MessageSender.SYSTEM,
        content_type=ContentType.TEMPLATE,
        content=rendered.text,
        language=template.language,
        payload={
            "email": {
                "to": lead.email,
                "subject": rendered.subject,
                "html": rendered.html,
                "template_code": template.code,
            },
            "ref": ref,
            "links": [target],
        },
    )
    session.add(message)
    session.flush()
    audit(
        session,
        "lead",
        lead.id,
        "email_queued",
        actor,
        after={"touchpoint_id": touchpoint.id, "template": template.code, "ref": ref},
    )
    return Queued(conversation, message, touchpoint)


def lead_for_ref(session: Session, ref: str | None) -> Lead | None:
    """The lead an email reference code belongs to (None if unknown or not unique)."""
    if not ref:
        return None
    lead_ids = set(
        session.scalars(
            select(Message.lead_id)
            .where(
                Message.direction == Direction.OUTBOUND,
                Message.payload["ref"].astext == ref.upper(),
            )
            .limit(5)
        )
    )
    if len(lead_ids) != 1:
        return None
    lead = session.get(Lead, lead_ids.pop())
    if lead is None or lead.merged_into_lead_id or console_leads.is_test(lead):
        return None
    return lead


# ---------------------------------------------------------------------------------------
# Sending
# ---------------------------------------------------------------------------------------
def sweep_stuck(session: Session, *, settings: Settings, now: datetime | None = None) -> int:
    now = now or _now()
    cutoff = now - timedelta(minutes=settings.email_sending_timeout_minutes)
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
            "Delivery unknown: the worker stopped while sending. Check the mailbox's Sent "
            "Items before sending again; it will not be resent automatically."
        )
    session.flush()
    return len(rows)


def sent_last_24h(session: Session, now: datetime) -> int:
    return session.scalar(
        select(func.count(Touchpoint.id)).where(
            Touchpoint.provider == PROVIDER,
            Touchpoint.direction == Direction.OUTBOUND,
            or_(
                Touchpoint.status == "sending",
                Touchpoint.sent_at >= now - timedelta(hours=24),
            ),
        )
    )


@dataclass
class _Planned:
    touchpoint_id: int
    message_id: int
    to: str
    subject: str
    html: str


def _cancel(touchpoint: Touchpoint, reason: str) -> None:
    touchpoint.status = "cancelled"
    touchpoint.error = reason


def _plan(session, touchpoint, *, now, settings) -> _Planned | None:
    message = session.scalar(select(Message).where(Message.touchpoint_id == touchpoint.id))
    lead = session.get(Lead, touchpoint.lead_id)
    email = ((message.payload or {}).get("email") or {}) if message else {}
    if not message or not lead or not email.get("html"):
        _cancel(touchpoint, "The email is no longer available")
        return None
    waiting_since = touchpoint.scheduled_at or touchpoint.created_at
    if waiting_since < now - timedelta(minutes=settings.email_max_queue_minutes):
        _cancel(
            touchpoint,
            f"Waited more than {settings.email_max_queue_minutes} minutes in the queue; "
            "not sent late",
        )
        return None
    problem = lead_problem(session, lead)
    if problem:
        _cancel(touchpoint, problem)
        return None
    if (lead.email or "").lower() != str(email.get("to") or "").lower():
        _cancel(touchpoint, "The lead's email address changed after the email was queued")
        return None
    return _Planned(touchpoint.id, message.id, lead.email, email["subject"], email["html"])


def _record_failure(touchpoint: Touchpoint, error: Exception, now: datetime) -> None:
    if isinstance(error, EmailError) and error.not_sent:
        if error.status == 429 and touchpoint.attempt_no < MAX_RATE_LIMIT_RETRIES:
            touchpoint.status = "queued"
            touchpoint.claimed_at = None
            touchpoint.attempt_no += 1
            touchpoint.scheduled_at = now + timedelta(
                seconds=min(60 * 2 ** (touchpoint.attempt_no - 2), 900)
            )
            touchpoint.error = f"Rate limited by Microsoft; retry {touchpoint.attempt_no}"
        elif error.kind == "not_allowed":
            _cancel(touchpoint, str(error))
        else:
            touchpoint.status = "failed"
            touchpoint.failed_at = now
            touchpoint.error = f"Not sent: {error}"
        return
    touchpoint.status = "failed"
    touchpoint.failed_at = now
    reason = str(error) if isinstance(error, EmailError) else type(error).__name__
    touchpoint.error = (
        f"Delivery unknown ({reason}). Check the mailbox's Sent Items before sending again."
    )


def process_outbound(session: Session, client, *, settings: Settings, limit: int = 50) -> int:
    """Send queued emails safely (see the module text). Commits."""
    now = _now()
    sweep_stuck(session, settings=settings, now=now)
    room = settings.email_daily_limit - sent_last_24h(session, now)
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
        plan = _plan(session, touchpoint, now=now, settings=settings)
        if plan is None:
            continue
        if len(plans) >= room:
            touchpoint.error = f"Daily limit of {settings.email_daily_limit} emails reached"
            continue  # stays queued; cancelled later if it waits too long
        touchpoint.status = "sending"
        touchpoint.claimed_at = now
        touchpoint.error = None
        plans.append(plan)
    session.commit()  # 1. claimed: from here on a crash can never cause a second send

    sent = 0
    for plan in plans:
        touchpoint = session.get(Touchpoint, plan.touchpoint_id)
        message = session.get(Message, plan.message_id)
        try:
            draft = client.create_draft(plan.to, plan.subject, plan.html)
        except Exception as error:  # noqa: BLE001 - only a draft: nothing was sent
            if not isinstance(error, EmailError):
                error = EmailError("draft_failed", f"Draft not created ({type(error).__name__})")
            _record_failure(touchpoint, error, _now())
            session.commit()
            continue
        payload = dict(message.payload or {})
        payload["graph"] = {
            "draft_id": draft.id,
            "internet_message_id": draft.internet_message_id,
            "conversation_id": draft.conversation_id,
        }
        message.payload = payload
        touchpoint.provider_message_id = draft.internet_message_id or draft.id
        session.commit()  # the draft's ids are kept even if the send result is lost
        try:
            client.send_draft(draft.id, plan.to)
        except Exception as error:  # noqa: BLE001 - every outcome is recorded on the row
            _record_failure(touchpoint, error, _now())
            if not isinstance(error, EmailError):
                logger.warning("Email send %s: %s", plan.touchpoint_id, type(error).__name__)
            session.commit()
            continue
        touchpoint.status = "sent"
        touchpoint.sent_at = _now()
        lead = session.get(Lead, touchpoint.lead_id)
        lead.last_outbound_at = max(filter(None, (lead.last_outbound_at, touchpoint.sent_at)))
        session.commit()  # 2. saved per email
        sent += 1
    return sent


# ---------------------------------------------------------------------------------------
# Events (click, open, unsubscribe, bounce, reply)
# ---------------------------------------------------------------------------------------
RANK = {"queued": 0, "sending": 0, "sent": 1, "clicked": 2, "replied": 3}


def _promote(touchpoint: Touchpoint | None, status: str) -> None:
    if touchpoint is not None and RANK.get(status, 0) > RANK.get(touchpoint.status, -1):
        touchpoint.status = status


def _add_event(session: Session, **values) -> bool:
    """Insert once (event_key is unique). True = new event."""
    result = session.execute(
        insert(EmailEvent)
        .values(**values)
        .on_conflict_do_nothing(constraint="uq_email_event_key")
        .returning(EmailEvent.id)
    )
    return result.scalar() is not None


def _touchpoint_for(session: Session, settings: Settings, token: str, kind: str) -> Touchpoint:
    data = links.read_token(_secret(settings), token)
    touchpoint = session.get(Touchpoint, data.touchpoint_id) if data else None
    if data is None or data.kind != kind or touchpoint is None or touchpoint.provider != PROVIDER:
        raise NotFoundError("This link is not valid.")
    return touchpoint


def looks_automatic(user_agent: str | None) -> bool:
    agent = (user_agent or "").lower()
    return not agent or any(bot in agent for bot in BOT_AGENTS)


def record_click(
    session: Session, token: str, *, settings: Settings, user_agent: str | None = None
) -> str:
    """Record a click and return where to send the browser (taken from the saved email)."""
    data = links.read_token(_secret(settings), token)
    touchpoint = _touchpoint_for(session, settings, token, "click")
    message = session.scalar(select(Message).where(Message.touchpoint_id == touchpoint.id))
    targets = list((message.payload or {}).get("links") or []) if message else []
    if not 0 <= data.index < len(targets):
        raise NotFoundError("This link is not valid.")
    now = _now()
    too_soon = touchpoint.sent_at is not None and (now - touchpoint.sent_at) < timedelta(
        seconds=settings.email_click_grace_seconds
    )
    automatic = looks_automatic(user_agent)
    counted = not (too_soon or automatic)
    _add_event(
        session,
        event_key=f"click:{uuid.uuid4()}",
        kind="click",
        lead_id=touchpoint.lead_id,
        touchpoint_id=touchpoint.id,
        message_id=message.id,
        counted=counted,
        detail={
            "link": data.index,
            "ignored": None if counted else ("too_soon" if too_soon else "link_checker"),
        },
        occurred_at=now,
    )
    if counted:
        _promote(touchpoint, "clicked")
        session.flush()
        scoring_service.score_quietly(session, touchpoint.lead_id, trigger=ScoreTrigger.CLICK)
    session.flush()
    return targets[data.index]


def record_open(session: Session, token: str, *, settings: Settings) -> None:
    """Opens are recorded once per email per hour; they never change the score."""
    data = links.read_token(_secret(settings), token)
    if data is None or data.kind != "open":
        return
    touchpoint = session.get(Touchpoint, data.touchpoint_id)
    if touchpoint is None or touchpoint.provider != PROVIDER:
        return
    now = _now()
    _add_event(
        session,
        event_key=f"open:{touchpoint.id}:{now:%Y%m%d%H}",
        kind="open",
        lead_id=touchpoint.lead_id,
        touchpoint_id=touchpoint.id,
        counted=False,
        detail={},
        occurred_at=now,
    )
    session.flush()


@dataclass(frozen=True)
class UnsubscribeView:
    masked_email: str
    already: bool


def _mask(email: str | None) -> str:
    if not email or "@" not in email:
        return "your address"
    name, domain = email.split("@", 1)
    return (name[:2] + "***" if len(name) > 2 else name[:1] + "***") + "@" + domain


def unsubscribe_view(session: Session, token: str, *, settings: Settings) -> UnsubscribeView:
    """What the confirmation page shows. Changes nothing (link checkers open links)."""
    touchpoint = _touchpoint_for(session, settings, token, "unsubscribe")
    lead = session.get(Lead, touchpoint.lead_id)
    already = _latest_consent(session, lead.id) == ConsentStatus.WITHDRAWN
    return UnsubscribeView(_mask(lead.email), already)


def confirm_unsubscribe(session: Session, token: str, *, settings: Settings) -> UnsubscribeView:
    """Only after the student pressed Confirm: email consent withdrawn, queued emails
    cancelled. Idempotent. Email only: WhatsApp and other channels are not changed."""
    touchpoint = _touchpoint_for(session, settings, token, "unsubscribe")
    lead = session.get(Lead, touchpoint.lead_id, with_for_update=True)
    view = UnsubscribeView(_mask(lead.email), True)
    if _latest_consent(session, lead.id) == ConsentStatus.WITHDRAWN:
        return view
    now = _now()
    session.add(
        ConsentRecord(
            lead_id=lead.id,
            channel=ConsentChannel.EMAIL,
            status=ConsentStatus.WITHDRAWN,
            source="email_unsubscribe",
            evidence={"touchpoint_id": touchpoint.id, "confirmed": True},
        )
    )
    _add_event(
        session,
        event_key=f"unsubscribe:{lead.id}:{now:%Y%m%d%H%M%S}",
        kind="unsubscribe",
        lead_id=lead.id,
        touchpoint_id=touchpoint.id,
        counted=False,
        detail={"confirmed": True},
        occurred_at=now,
    )
    for queued in session.scalars(
        select(Touchpoint).where(
            Touchpoint.lead_id == lead.id,
            Touchpoint.provider == PROVIDER,
            Touchpoint.status == "queued",
        )
    ):
        _cancel(queued, "The student unsubscribed from email")
    session.flush()
    audit(
        session, "lead", lead.id, "email_unsubscribe", None, after={"touchpoint_id": touchpoint.id}
    )
    return view


def _latest_email_touchpoint(session: Session, lead_id: uuid.UUID) -> Touchpoint | None:
    return session.scalar(
        select(Touchpoint)
        .where(
            Touchpoint.lead_id == lead_id,
            Touchpoint.provider == PROVIDER,
            Touchpoint.direction == Direction.OUTBOUND,
        )
        .order_by(Touchpoint.id.desc())
        .limit(1)
    )


def _record_bounce(session: Session, lead: Lead, item, now: datetime) -> None:
    touchpoint = _latest_email_touchpoint(session, lead.id)
    if not _add_event(
        session,
        event_key=f"msg:{item.id}",
        kind="bounce",
        lead_id=lead.id,
        touchpoint_id=touchpoint.id if touchpoint else None,
        provider_message_id=item.id,
        counted=False,
        detail={"subject": item.subject[:200]},
        occurred_at=now,
    ):
        return
    if touchpoint is not None and touchpoint.status not in ("replied",):
        touchpoint.status = "bounced"
        touchpoint.error = "Bounced: " + item.subject[:160]
    check = session.get(LeadContactCheck, lead.id)
    if check is None:
        check = LeadContactCheck(lead_id=lead.id)
        session.add(check)
    check.email_valid = False
    check.details = {**(check.details or {}), "email_issue": "bounced"}
    session.flush()


def _record_reply(session: Session, lead: Lead, item, text: str, now: datetime) -> None:
    touchpoint = _latest_email_touchpoint(session, lead.id)
    conversation = session.scalar(
        select(Conversation)
        .where(Conversation.lead_id == lead.id, Conversation.channel == ConversationChannel.EMAIL)
        .order_by(Conversation.id.desc())
        .limit(1)
    )
    if conversation is None:
        return
    received = datetime.fromisoformat(item.received_at.replace("Z", "+00:00")) if (
        item.received_at
    ) else now  # fmt: skip
    inbound_tp = Touchpoint(
        lead_id=lead.id,
        channel=ConversationChannel.EMAIL,
        direction=Direction.INBOUND,
        provider=PROVIDER,
        status="replied",
        created_at=received,
    )
    session.add(inbound_tp)
    session.flush()
    message = Message(
        conversation_id=conversation.id,
        lead_id=lead.id,
        touchpoint_id=inbound_tp.id,
        direction=Direction.INBOUND,
        sender=MessageSender.STUDENT,
        content_type=ContentType.TEXT,
        content=text or "(no text)",
        payload={"note": "email reply: the agent answers email in Phase B"},
        created_at=received,
    )
    session.add(message)
    session.flush()
    if not _add_event(
        session,
        event_key=f"msg:{item.id}",
        kind="reply",
        lead_id=lead.id,
        touchpoint_id=touchpoint.id if touchpoint else None,
        message_id=message.id,
        provider_message_id=item.id,
        counted=True,
        detail={},
        occurred_at=received,
    ):
        session.delete(message)
        session.delete(inbound_tp)
        session.flush()
        return
    _promote(touchpoint, "replied")
    conversation.last_message_at = max(filter(None, (conversation.last_message_at, received)))
    lead.last_inbound_at = max(filter(None, (lead.last_inbound_at, received)))
    session.flush()
    scoring_service.score_quietly(session, lead.id, trigger=ScoreTrigger.MESSAGE)


@dataclass
class MailboxResult:
    read: int = 0
    bounces: int = 0
    replies: int = 0
    skipped: int = 0


def check_mailbox(session: Session, client, *, settings: Settings) -> MailboxResult:
    """Read ONLY the EMAIL_READ_FOLDER folder since the last check. Commits."""
    mailbox_address = settings.email_mailbox.strip().lower()
    folder = settings.email_read_folder.strip()
    state = session.get(MailboxSync, (mailbox_address, folder), with_for_update=True)
    if state is None:
        state = MailboxSync(mailbox=mailbox_address, folder=folder)
        session.add(state)
        session.flush()
    result = MailboxResult()
    try:
        if not state.folder_id:
            state.folder_id = client.find_folder(folder)
        items, delta_link = client.delta(state.folder_id, state.delta_link)
    except EmailError as error:
        state.last_error = str(error)
        session.commit()
        raise
    now = _now()
    for raw in items:
        if "@removed" in raw:
            continue
        item = item_from_graph(raw)
        result.read += 1
        ref = links.ref_in_subject(item.subject, settings.email_subject_tag)
        lead = lead_for_ref(session, ref)
        if lead is None or not item.id:
            result.skipped += 1  # not ours: skipped, nothing saved
            continue
        if session.scalar(select(EmailEvent.id).where(EmailEvent.event_key == f"msg:{item.id}")):
            continue  # already handled
        if mailbox.is_bounce(item.sender, item.subject):
            _record_bounce(session, lead, item, now)
            result.bounces += 1
            continue
        if item.sender == mailbox_address:
            result.skipped += 1  # our own email (e.g. copied by a rule)
            continue
        text = mailbox.new_text(client.message_text(item.id) or item.preview)
        _record_reply(session, lead, item, text, now)
        result.replies += 1
    state.delta_link = delta_link
    state.last_synced_at = now
    state.last_error = None
    session.commit()
    return result


def email_clicks(session: Session, lead_id: uuid.UUID, *, days: int = 7, now=None) -> int:
    """Counted clicks (not link checkers) in the last `days` days, for the score."""
    since = (now or _now()) - timedelta(days=days)
    return session.scalar(
        select(func.count(EmailEvent.id)).where(
            EmailEvent.lead_id == lead_id,
            EmailEvent.kind == "click",
            EmailEvent.counted.is_(True),
            EmailEvent.occurred_at >= since,
        )
    )


def status(session: Session, settings: Settings) -> dict[str, Any]:
    """For the worker's --check and the API: settings problems and the folder state."""
    state = session.get(
        MailboxSync, (settings.email_mailbox.strip().lower(), settings.email_read_folder.strip())
    )
    return {
        "enabled": settings.email_enabled,
        "live_send": settings.email_live_send_enabled,
        "problems": settings.email_live_send_problems(),
        "folder": settings.email_read_folder,
        "last_check": state.last_synced_at if state else None,
        "last_error": state.last_error if state else None,
    }
