"""Hand-off between the AI and a counsellor on WhatsApp (Part 4).

    chat_info        AI or counsellor mode, who took over, 24-hour window, why it was handed
                     over (asked for a person / finished questions / Hot / message limit),
                     the AI's handover note, unread student messages
    take_over        the counsellor takes the chat: the AI stops answering (STOP and
                     'wrong number' are still handled at once)
    hand_back        back to the AI (it carries on with any questions left)
    send_reply       the counsellor writes to the student; the WhatsApp worker sends it
                     (same checks as every send: consent, suppression, test numbers,
                     24-hour window, no duplicates). Counts as first contact.
    mark_seen        the counsellor has read the chat
    announce         when a lead is assigned: "Priya from Yangpoo will contact you ..."
                     (only inside the 24-hour window, only once per assignment)

No schema change: the mode lives in the conversation's agent state.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import String, cast, func, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import BadRequestError, ConflictError
from app.models import Assignment, Conversation, Lead, Message, StaffUser, Touchpoint
from app.models.enums import (
    AssignmentStatus,
    ContentType,
    ConversationChannel,
    ConversationStatus,
    Direction,
    MessageSender,
)
from app.services import lead_cleaning, routing_service
from app.services.agent.state import AgentState
from app.services.changes import audit

MAX_REPLY = 4000
HANDOVER_REASONS = {
    "asked_for_person": "Student asked for a person",
    "turn_limit": "Long chat (message limit reached)",
    "callback_requested": "Student asked for a call back",
    "finished": "AI finished the questions",
    "hot": "Lead turned Hot",
}


def _now() -> datetime:
    return datetime.now(UTC)


def whatsapp_chat(session: Session, lead_id: uuid.UUID, *, lock: bool = False):
    query = (
        select(Conversation)
        .where(
            Conversation.lead_id == lead_id,
            Conversation.channel == ConversationChannel.WHATSAPP,
            Conversation.status == ConversationStatus.OPEN,
        )
        .order_by(Conversation.id.desc())
        .limit(1)
    )
    if lock:
        query = query.with_for_update()
    return session.scalar(query)


def handover_reason(state: AgentState, lead: Lead) -> str | None:
    if state.handover and state.handover.get("reason"):
        return state.handover["reason"]
    if state.stage == "done":
        return "finished"
    if lead.current_tier == "hot":
        return "hot"
    return None


def unread_counts(session: Session, lead_ids: list[uuid.UUID]) -> dict[uuid.UUID, int]:
    """Student WhatsApp messages the counsellor hasn't opened yet, per lead."""
    if not lead_ids:
        return {}
    chats = session.execute(
        select(Conversation.id, Conversation.lead_id, Conversation.agent_state).where(
            Conversation.lead_id.in_(lead_ids),
            Conversation.channel == ConversationChannel.WHATSAPP,
            Conversation.status == ConversationStatus.OPEN,
        )
    ).all()
    counts: dict[uuid.UUID, int] = {}
    for chat_id, lead_id, raw in chats:
        seen = int((raw or {}).get("seen_message_id") or 0)
        n = session.scalar(
            select(func.count(Message.id)).where(
                Message.conversation_id == chat_id,
                Message.direction == Direction.INBOUND,
                Message.id > seen,
            )
        )
        counts[lead_id] = counts.get(lead_id, 0) + int(n or 0)
    return counts


# The AI's handover note is stored as a record (agent/handover.build_note, plus the
# analysis summary); the counsellor screen shows it as text.
def _note_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, list | tuple):
        return "; ".join(text for item in value if (text := _note_text(item)))
    if isinstance(value, dict):
        return "; ".join(f"{k}: {text}" for k, v in value.items() if (text := _note_text(v)))
    return str(value).strip()


def format_handover_note(note: Any) -> str | None:
    """The handover note as text: a record becomes readable lines (empty parts left out),
    text stays as it is, no note gives None."""
    if note is None:
        return None
    if not isinstance(note, dict):
        return _note_text(note) or None
    lines = []

    def line(label: str, value: Any) -> None:
        if text := _note_text(value):
            lines.append(f"{label}: {text}")

    line("Reason", note.get("reason_text") or note.get("reason"))
    line("Programme", note.get("programme"))
    line("Preferred time", note.get("preferred_time"))
    answers = note.get("answers")
    if isinstance(answers, dict) and any(_note_text(v) for v in answers.values()):
        lines.append("Answers:")
        lines.extend(f"- {k}: {text}" for k, v in answers.items() if (text := _note_text(v)))
    line("Open questions", note.get("open_questions"))
    line("Objections", note.get("objections"))
    line("Eligibility", note.get("eligibility_summary") or note.get("eligibility"))
    line("Summary", note.get("summary"))
    line("Sentiment", note.get("sentiment"))
    line("Next best action", note.get("next_best_action_label") or note.get("next_best_action"))
    line("Student said", note.get("key_facts"))
    return "\n".join(lines) or None


def chat_info(session: Session, lead: Lead) -> dict[str, Any]:
    chat = whatsapp_chat(session, lead.id)
    if chat is None:
        return {
            "conversation_id": None,
            "mode": "none",
            "taken_by": None,
            "window_open": False,
            "window_ends_at": None,
            "handover_reason": "hot" if lead.current_tier == "hot" else None,
            "handover_label": HANDOVER_REASONS["hot"] if lead.current_tier == "hot" else None,
            "handover_note": None,
            "unread": 0,
        }
    state = AgentState.from_dict(chat.agent_state)
    reason = handover_reason(state, lead)
    now = _now()
    return {
        "conversation_id": chat.id,
        "mode": "counsellor" if state.human else "ai",
        "taken_by": (state.human or {}).get("name"),
        "window_open": bool(chat.service_window_ends_at and chat.service_window_ends_at > now),
        "window_ends_at": chat.service_window_ends_at,
        "handover_reason": reason,
        "handover_label": HANDOVER_REASONS.get(reason or "", reason),
        "handover_note": format_handover_note((state.handover or {}).get("note")),
        "unread": unread_counts(session, [lead.id]).get(lead.id, 0),
    }


def _chat_for(session: Session, lead_id: uuid.UUID, user: StaffUser):
    lead = routing_service.get_lead_for(session, lead_id, user)
    chat = whatsapp_chat(session, lead.id, lock=True)
    if chat is None:
        raise BadRequestError("This lead has no open WhatsApp chat.")
    return lead, chat, AgentState.from_dict(chat.agent_state)


def _latest_id(session: Session, chat: Conversation) -> int:
    return int(
        session.scalar(select(func.max(Message.id)).where(Message.conversation_id == chat.id)) or 0
    )


def take_over(session: Session, lead_id: uuid.UUID, user: StaffUser) -> dict[str, Any]:
    lead, chat, state = _chat_for(session, lead_id, user)
    if not state.human or state.human.get("staff_id") != str(user.id):
        before = state.human
        state.human = {
            "staff_id": str(user.id),
            "name": user.full_name,
            "since": _now().isoformat(),
        }
        chat.agent_state = state.to_dict()
        session.flush()
        audit(session, "conversation", chat.id, "counsellor_took_over", user,
              before={"human": before}, after={"human": state.human})  # fmt: skip
    return chat_info(session, lead)


def hand_back(session: Session, lead_id: uuid.UUID, user: StaffUser) -> dict[str, Any]:
    lead, chat, state = _chat_for(session, lead_id, user)
    if state.human:
        before = state.human
        state.human = None
        if state.stage == "handover":
            state.stage = "asking"  # the AI carries on with the questions left
            state.handover = None  # a new request for a person hands over again
        chat.agent_state = state.to_dict()
        session.flush()
        audit(session, "conversation", chat.id, "handed_back_to_ai", user,
              before={"human": before}, after={"stage": state.stage})  # fmt: skip
    return chat_info(session, lead)


def mark_seen(session: Session, lead_id: uuid.UUID, user: StaffUser) -> int:
    lead = routing_service.get_lead_for(session, lead_id, user)
    chat = whatsapp_chat(session, lead.id, lock=True)
    if chat is None:
        return 0
    state = AgentState.from_dict(chat.agent_state)
    latest = _latest_id(session, chat)
    if latest > state.seen_message_id:
        state.seen_message_id = latest
        chat.agent_state = state.to_dict()
        session.flush()
    return latest


def _queue(session: Session, chat: Conversation, lead: Lead, text: str, sender: str) -> Message:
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
        conversation_id=chat.id,
        lead_id=lead.id,
        direction=Direction.OUTBOUND,
        sender=sender,
        content_type=ContentType.TEXT,
        content=text,
        touchpoint_id=touchpoint.id,
    )
    session.add(message)
    session.flush()
    return message


def send_reply(
    session: Session, lead_id: uuid.UUID, user: StaffUser, text: str, *, settings: Settings
) -> Message:
    text = (text or "").strip()
    if not text:
        raise BadRequestError("The message is empty.")
    if len(text) > MAX_REPLY:
        raise BadRequestError(f"Keep the message under {MAX_REPLY} characters.")
    lead, chat, state = _chat_for(session, lead_id, user)
    if lead.do_not_contact:
        raise BadRequestError("This lead asked not to be contacted.")
    reason = lead_cleaning.suppressed(session, lead)
    if reason:
        raise BadRequestError(f"This lead is on the suppression list ({reason}).")
    if not chat.service_window_ends_at or chat.service_window_ends_at <= _now():
        raise ConflictError(
            "The student hasn't written in the last 24 hours, so WhatsApp only allows an "
            "approved template. Send a template or call the student."
        )
    if not state.human:  # replying means the counsellor has the chat now
        state.human = {
            "staff_id": str(user.id),
            "name": user.full_name,
            "since": _now().isoformat(),
        }
    message = _queue(session, chat, lead, text, MessageSender.COUNSELLOR)
    state.seen_message_id = max(state.seen_message_id, message.id)
    chat.agent_state = state.to_dict()
    assignment = routing_service.active_assignment(session, lead.id)
    if assignment is not None and assignment.first_contact_at is None:
        assignment.first_contact_at = _now()
    session.flush()
    audit(session, "message", message.id, "counsellor_reply", user,
          after={"lead_id": str(lead.id), "touchpoint_id": message.touchpoint_id})  # fmt: skip
    return message


ANNOUNCE = {
    "en": "Hi {first}, {counsellor} from Yangpoo admissions will contact you {when}.",
    "hi": "Namaste {first}, Yangpoo admissions se {counsellor} aapse {when_hi} contact karenge.",
}


def _when(minutes: int) -> tuple[str, str]:
    if minutes <= 60:
        return f"within {minutes} minutes", f"{minutes} minute mein"
    hours = round(minutes / 60)
    return f"within {hours} hours", f"{hours} ghante mein"


def announce(
    session: Session, lead: Lead, staff: StaffUser, assignment: Assignment, *, settings: Settings
) -> Message | None:
    """Tell the student who will contact them (inside the 24-hour window only)."""
    if assignment.status != AssignmentStatus.ACTIVE or lead.do_not_contact:
        return None
    chat = whatsapp_chat(session, lead.id)
    if chat is None or not chat.service_window_ends_at or chat.service_window_ends_at <= _now():
        return None
    state = AgentState.from_dict(chat.agent_state)
    first = (lead.first_name or (lead.full_name or "").split(" ")[0] or "there").strip().title()
    counsellor = (staff.full_name or "A counsellor").split(" ")[0]
    when, when_hi = _when(settings.assignment_sla_minutes)
    template = ANNOUNCE["hi" if state.language == "hi" else "en"]
    text = template.format(first=first, counsellor=counsellor, when=when, when_hi=when_hi)
    return _queue(session, chat, lead, text, MessageSender.SYSTEM)


# ---------------------------------------------------------------------------------------
# Telling the counsellor (email, from the LQA mailbox)
# ---------------------------------------------------------------------------------------
NOTIFY_WITHIN_HOURS = 6


def _notify_html(staff: StaffUser, lead: Lead, assignment: Assignment, info: dict, url: str):
    from html import escape

    rows = [
        ("Lead", lead.full_name or "-"),
        ("Programme", lead.programme_code or lead.course_enquired or "-"),
        ("Tier", (lead.current_tier or "-").title()),
        ("Why", info.get("handover_label") or "-"),
        (
            "Contact by",
            assignment.sla_due_at.astimezone(routing_service.IST).strftime("%d %b %Y, %I:%M %p IST")
            if assignment.sla_due_at
            else "-",
        ),  # fmt: skip
        ("AI summary", lead.ai_summary or "-"),
    ]
    table = "".join(
        f"<tr><td style='padding:4px 12px 4px 0;color:#555'>{escape(k)}</td>"
        f"<td style='padding:4px 0'>{escape(str(v))}</td></tr>"
        for k, v in rows
    )
    link = f"<p><a href='{escape(url)}'>Open My leads</a></p>" if url else ""
    first = escape((staff.full_name or "").split(" ")[0] or "there")
    return (
        f"<p>Hi {first},</p><p>A new lead has been assigned to you.</p><table>{table}</table>{link}"
    )


def notify_counsellors(session: Session, settings: Settings, client) -> dict[str, int]:
    """Email each counsellor about new assignments. At most once per assignment: the
    'counsellor_notified' audit row is saved and committed before the send."""
    from datetime import timedelta

    from app.models import AuditLog

    since = _now() - timedelta(hours=NOTIFY_WITHIN_HOURS)
    done = select(AuditLog.entity_id).where(
        AuditLog.entity == "assignment", AuditLog.action == "counsellor_notified"
    )
    rows = session.execute(
        select(Assignment, StaffUser, Lead)
        .join(StaffUser, StaffUser.id == Assignment.staff_id)
        .join(Lead, Lead.id == Assignment.lead_id)
        .where(
            Assignment.status == AssignmentStatus.ACTIVE,
            Assignment.assigned_at >= since,
            cast(Assignment.id, String).not_in(done),
        )
        .order_by(Assignment.id)
        .limit(50)
    ).all()
    result = {"notified": 0, "failed": 0}
    url = settings.app_public_url.rstrip("/") + "/my-leads" if settings.app_public_url else ""
    for assignment, staff, lead in rows:
        info = chat_info(session, lead)
        html = _notify_html(staff, lead, assignment, info, url)
        subject = f"New lead: {lead.full_name or 'a student'} ({(lead.current_tier or '').title()})"
        audit(session, "assignment", assignment.id, "counsellor_notified", None,
              after={"to": staff.email})  # fmt: skip
        session.commit()
        try:
            draft = client.create_draft(staff.email, subject, html)
            client.send_draft(draft.id, staff.email)
            result["notified"] += 1
        except Exception as error:  # noqa: BLE001 - one failed email must not stop the rest
            result["failed"] += 1
            audit(session, "assignment", assignment.id, "counsellor_notify_failed", None,
                  after={"error": type(error).__name__})  # fmt: skip
            session.commit()
    return result
