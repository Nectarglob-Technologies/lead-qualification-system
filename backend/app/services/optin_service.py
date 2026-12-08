"""Opting back in after STOP: the student's START keyword and the admin's "Lift opt-out".

STOP (conversation_service._opt_out) withdraws consent on every channel, sets
do_not_contact, adds the phone and email to the suppression list (reason opted_out) and
closes the lead. Two ways back:

START (student, WhatsApp only)
    The student sends START, SUBSCRIBE, UNSTOP or START AGAIN. It is applied automatically
    only when the block came from the student's own STOP and nothing else:
      - the latest WhatsApp/all consent record is withdrawn by the STOP keyword
      - every suppression entry for the lead's phones and email has reason opted_out
      - the lead was not erased
    Then WhatsApp consent is granted again (email consent stays withdrawn: the STOP's
    "all" record is still the latest one for email), do_not_contact is cleared, the
    opted_out entries are removed, the lead is reopened and one confirmation is queued.
    Otherwise the message is saved with no reply and the lead shows "asked to start again"
    for an admin.

Lift opt-out (admin, with a mandatory note)
    For blocks START cannot lift (CRM do-not-disturb, staff entries, wrong number...) or for
    the email channel. Grants consent on the chosen channels, clears do_not_contact, removes
    the lead's suppression entries and reopens a lead closed by the opt-out. Audited.

These functions only flush; the caller commits.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.errors import BadRequestError
from app.models import ConsentRecord, Lead, Message, SuppressionEntry
from app.models.enums import ConsentChannel, ConsentStatus, LeadStatus
from app.services import console_leads
from app.services.changes import audit
from app.services.privacy_service import ERASED

START_KEYWORDS = frozenset({"start", "subscribe", "unstop", "start again"})
STOP_SOURCE = "stop_keyword"
START_SOURCE = "start_keyword"
OPTED_OUT = "opted_out"
NEEDS_ADMIN = "needs_admin"
# A lead closed by the opt-out is reopened to READY by an admin (cleaned before, so the
# next campaign may contact it again) and to ENGAGED by START (the student is chatting).
REOPEN_REASON = "opted_out"


def is_start_keyword(text: str | None) -> bool:
    """START, Start!, " start again " ... The whole message must be the keyword."""
    if not text:
        return False
    words = re.sub(r"[^\w\s]", " ", text.lower()).split()
    return " ".join(words) in START_KEYWORDS


def entries(session: Session, lead: Lead) -> list[SuppressionEntry]:
    phones = [p for p in (lead.phone_e164, lead.alt_phone_e164) if p]
    conditions = []
    if phones:
        conditions.append(SuppressionEntry.phone_e164.in_(phones))
    if lead.email:
        conditions.append(func.lower(SuppressionEntry.email) == lead.email.lower())
    if not conditions:
        return []
    return list(
        session.scalars(
            select(SuppressionEntry).where(or_(*conditions)).order_by(SuppressionEntry.id)
        )
    )


def _latest_whatsapp_consent(session: Session, lead: Lead) -> ConsentRecord | None:
    return session.scalar(
        select(ConsentRecord)
        .where(
            ConsentRecord.lead_id == lead.id,
            ConsentRecord.channel.in_([ConsentChannel.WHATSAPP, ConsentChannel.ALL]),
        )
        .order_by(ConsentRecord.recorded_at.desc(), ConsentRecord.id.desc())
        .limit(1)
    )


def is_blocked(session: Session, lead: Lead) -> bool:
    return bool(lead.do_not_contact or entries(session, lead))


def start_refusal(session: Session, lead: Lead) -> str | None:
    """Why START cannot be applied automatically (None = it can)."""
    if lead.full_name == ERASED:
        return "the lead's data was erased"
    if console_leads.is_test(lead):
        return "test console lead"
    latest = _latest_whatsapp_consent(session, lead)
    if latest is None or latest.status != ConsentStatus.WITHDRAWN or latest.source != STOP_SOURCE:
        return "the opt-out did not come from the student's STOP message"
    others = sorted({e.reason for e in entries(session, lead) if e.reason != OPTED_OUT})
    if others:
        return "also on the suppression list for: " + ", ".join(others)
    return None


def _remove_entries(session: Session, entries: list[SuppressionEntry], actor, note: str | None):
    removed = []
    for entry in entries:
        before = {"phone": entry.phone_e164, "email": entry.email, "reason": entry.reason}
        audit(
            session,
            "suppression_list",
            entry.id,
            "delete",
            actor,
            before=before,
            after={"note": note} if note else {"source": START_SOURCE},
        )
        removed.append(before)
        session.delete(entry)
    session.flush()
    return removed


def _clear_do_not_contact(session: Session, lead: Lead, actor, source: str) -> None:
    if lead.do_not_contact:
        lead.do_not_contact = False
        audit(
            session,
            "lead",
            lead.id,
            "do_not_contact",
            actor,
            before={"do_not_contact": True},
            after={"do_not_contact": False, "source": source},
        )


def _reopen(session: Session, lead: Lead, status: str, actor, source: str) -> None:
    if lead.status != LeadStatus.CLOSED or lead.close_reason != REOPEN_REASON:
        return
    before = {"status": lead.status, "close_reason": lead.close_reason}
    lead.status = status
    lead.close_reason = None
    audit(
        session,
        "lead",
        lead.id,
        "status",
        actor,
        before=before,
        after={"status": status, "close_reason": None, "source": source},
    )


def apply_start(session: Session, lead: Lead, *, evidence: dict) -> None:
    """START accepted (start_refusal returned None): WhatsApp consent only."""
    record = ConsentRecord(
        lead_id=lead.id,
        channel=ConsentChannel.WHATSAPP,
        status=ConsentStatus.GRANTED,
        source=START_SOURCE,
        evidence=evidence,
    )
    session.add(record)
    session.flush()
    audit(
        session,
        "consent_record",
        record.id,
        "create",
        None,
        after={"lead": str(lead.id), "channel": "whatsapp", "status": "granted"},
    )
    _clear_do_not_contact(session, lead, None, START_SOURCE)
    # The STOP put the email on the list too; it must go, or the phone-or-email match would
    # still block WhatsApp. Email stays off through the withdrawn consent record.
    _remove_entries(session, entries(session, lead), None, None)
    _reopen(session, lead, LeadStatus.ENGAGED, None, START_SOURCE)
    session.flush()


def start_requested(session: Session, lead: Lead) -> bool:
    """The student sent START but it needs an admin (shown while the lead is blocked)."""
    return bool(
        session.scalar(
            select(Message.id)
            .where(
                Message.lead_id == lead.id,
                Message.payload["start_request"].astext == NEEDS_ADMIN,
            )
            .limit(1)
        )
    )


CHANNELS = {
    "whatsapp": [ConsentChannel.WHATSAPP],
    "email": [ConsentChannel.EMAIL],
    "all": [ConsentChannel.WHATSAPP, ConsentChannel.EMAIL],
}


@dataclass
class LiftResult:
    granted: list[str]
    removed: list[dict] = field(default_factory=list)
    reopened: bool = False


def lift_opt_out(session: Session, lead: Lead, *, channels: str, note: str, actor) -> LiftResult:
    """Admin decision, with the note kept as evidence and in the audit."""
    note = (note or "").strip()
    if len(note) < 10:
        raise BadRequestError("A note of at least 10 characters is required.")
    if channels not in CHANNELS:
        raise BadRequestError("Channels must be whatsapp, email or all.")
    if lead.full_name == ERASED:
        raise BadRequestError("This lead's data was erased: it cannot be contacted again.")
    if lead.merged_into_lead_id:
        raise BadRequestError("This lead was merged: lift the opt-out on the lead it went into.")
    if console_leads.is_test(lead):
        raise BadRequestError("Test console leads cannot be changed here.")
    if not is_blocked(session, lead) and not _any_withdrawn(session, lead, channels):
        raise BadRequestError("This lead has not opted out on those channels.")

    evidence = {"by": str(actor.id), "note": note}
    granted = []
    for channel in CHANNELS[channels]:
        record = ConsentRecord(
            lead_id=lead.id,
            channel=channel,
            status=ConsentStatus.GRANTED,
            source="staff_lift_opt_out",
            evidence=evidence,
        )
        session.add(record)
        session.flush()
        audit(
            session,
            "consent_record",
            record.id,
            "create",
            actor,
            after={"lead": str(lead.id), "channel": channel, "status": "granted", "note": note},
        )
        granted.append(str(channel))
    _clear_do_not_contact(session, lead, actor, "staff_lift_opt_out")
    removed = _remove_entries(session, entries(session, lead), actor, note)
    was_closed = lead.status == LeadStatus.CLOSED and lead.close_reason == REOPEN_REASON
    _reopen(session, lead, LeadStatus.READY, actor, "staff_lift_opt_out")
    audit(
        session,
        "lead",
        lead.id,
        "lift_opt_out",
        actor,
        after={"channels": granted, "note": note, "suppression_removed": removed},
    )
    session.flush()
    return LiftResult(granted=granted, removed=removed, reopened=was_closed)


def _any_withdrawn(session: Session, lead: Lead, channels: str) -> bool:
    for channel in CHANNELS[channels]:
        latest = session.scalar(
            select(ConsentRecord.status)
            .where(
                ConsentRecord.lead_id == lead.id,
                ConsentRecord.channel.in_([channel, ConsentChannel.ALL]),
            )
            .order_by(ConsentRecord.recorded_at.desc(), ConsentRecord.id.desc())
            .limit(1)
        )
        if latest == ConsentStatus.WITHDRAWN:
            return True
    return False
