"""Data cleaning, Stage 1 (Step 12): duplicates, contact checks, suppression list, exclusions.

* Same phone or same email = the same person: merged automatically into the oldest lead.
  The duplicate keeps its row (status excluded, reason duplicate, merged_into_lead_id) and its
  source records, CRM history and consent move to the kept lead, so no history is lost.
* Similar name in the same city (pg_trgm) = a POSSIBLE duplicate: only flagged for review.
* Phone and email checks are saved in lq.lead_contact_check. Phone active, WhatsApp and DND
  need provider accounts (Steps 23-26) and stay unknown (empty) until then.
* Excluded, with one main reason: opted_out (suppression list / STOP / DND), enrolled,
  joined_elsewhere, not_interested (recent), wrong_number, active_with_counsellor,
  no_valid_contact. Everything else becomes 'ready'.
"""

from __future__ import annotations

import uuid
from datetime import date
from typing import Any

from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session

from app.core.errors import BadRequestError, NotFoundError
from app.models import (
    ConsentRecord,
    CrmHistory,
    Lead,
    LeadContactCheck,
    LeadSourceRecord,
    SuppressionEntry,
)
from app.models.enums import LeadStatus
from app.services import lead_rules as R
from app.services.changes import audit
from app.services.crm_analysis import HistorySummary
from app.services.lead_parsing import parse_email, parse_lead_phone

# Phase 3 may (re)process leads only in these states; later states belong to outreach.
PROCESSABLE = (LeadStatus.NEW, LeadStatus.READY, LeadStatus.EXCLUDED)
EXCLUSION_ORDER = [
    "opted_out",
    "enrolled",
    "joined_elsewhere",
    "not_interested",
    "wrong_number",
    "active_with_counsellor",
    "no_valid_contact",
]
FILL_FIELDS = (
    "full_name",
    "first_name",
    "email",
    "phone_e164",
    "alt_phone_e164",
    "city",
    "state",
    "preferred_language",
    "crm_lead_id",
)


# ---------------------------------------------------------------------------
# Duplicates
# ---------------------------------------------------------------------------
def _contact_keys(lead: Lead) -> tuple[str | None, str | None]:
    phone = lead.phone_e164 if lead.phone_e164 and parse_lead_phone(lead.phone_e164).valid else None
    email = lead.email.lower() if lead.email and parse_email(lead.email).valid else None
    return phone, email


def find_exact_duplicates(session: Session, lead: Lead) -> list[Lead]:
    """Other not-merged leads with the same valid phone or email."""
    phone, email = _contact_keys(lead)
    conditions = []
    if phone:
        conditions += [Lead.phone_e164 == phone, Lead.alt_phone_e164 == phone]
    if email:
        conditions.append(func.lower(Lead.email) == email)
    if not conditions:
        return []
    return list(
        session.scalars(
            select(Lead).where(
                or_(*conditions), Lead.id != lead.id, Lead.merged_into_lead_id.is_(None)
            )
        )
    )


def merge_into(session: Session, duplicate: Lead, primary: Lead, actor=None, how="auto") -> None:
    """Move everything from `duplicate` to `primary`; `duplicate` stays as an excluded record."""
    if duplicate.id == primary.id:
        return
    for model in (LeadSourceRecord, CrmHistory, ConsentRecord):
        session.execute(
            update(model).where(model.lead_id == duplicate.id).values(lead_id=primary.id)
        )
    for field in FILL_FIELDS:
        if field == "crm_lead_id":
            continue  # unique: each CRM id stays on its own record
        if getattr(primary, field) in (None, "") and getattr(duplicate, field):
            setattr(primary, field, getattr(duplicate, field))
    if duplicate.do_not_contact:
        primary.do_not_contact = True
    # the most recent enquiry decides recency, source and course
    if duplicate.enquiry_date and (
        primary.enquiry_date is None or duplicate.enquiry_date > primary.enquiry_date
    ):
        primary.enquiry_date = duplicate.enquiry_date
        for field in ("lead_source", "source_campaign", "course_enquired"):
            if getattr(duplicate, field):
                setattr(primary, field, getattr(duplicate, field))
    duplicate.status = LeadStatus.EXCLUDED
    duplicate.exclusion_reason = "duplicate"
    duplicate.merged_into_lead_id = primary.id
    duplicate.outreach_priority = None
    session.flush()
    for lead in (primary, duplicate):  # reload the moved rows on next access
        session.expire(lead, ["source_records", "crm_history", "consents"])
    audit(
        session,
        "lead",
        duplicate.id,
        "merge",
        actor,
        after={"merged_into": str(primary.id), "how": how},
    )


def _keep_order(lead: Lead) -> tuple:
    """Which lead of a duplicate group is kept: the one saved first; leads saved by the same
    import share created_at, so then the earliest enquiry, then the CRM id (never random)."""
    return (
        lead.created_at,
        lead.enquiry_date or date.max,
        lead.crm_lead_id or "\uffff",
        str(lead.id),
    )


def primary_of(session: Session, lead: Lead) -> Lead:
    """The lead a merged duplicate now lives in (follows merges of merges)."""
    seen = {lead.id}
    while lead.merged_into_lead_id is not None:
        nxt = session.get(Lead, lead.merged_into_lead_id)
        if nxt is None or nxt.id in seen:
            break
        seen.add(nxt.id)
        lead = nxt
    return lead


def merge_exact_duplicates(session: Session, leads: list[Lead]) -> dict[uuid.UUID, uuid.UUID]:
    """Merge every group of same-phone/same-email leads. Returns {duplicate id: kept id}."""
    merged: dict[uuid.UUID, uuid.UUID] = {}
    for lead in leads:
        if lead.merged_into_lead_id is not None or lead.id in merged:
            continue
        group = [lead, *find_exact_duplicates(session, lead)]
        if len(group) < 2:
            continue
        group.sort(key=_keep_order)
        primary = group[0]
        for duplicate in group[1:]:
            merge_into(session, duplicate, primary)
            merged[duplicate.id] = primary.id
    return merged


def possible_duplicates(session: Session, lead: Lead) -> list[uuid.UUID]:
    """Similar name (pg_trgm) in the same city, different contact details. Review only."""
    if not lead.full_name or not lead.city:
        return []
    rows = session.scalars(
        select(Lead.id).where(
            Lead.id != lead.id,
            Lead.merged_into_lead_id.is_(None),
            func.lower(Lead.city) == lead.city.lower(),
            func.similarity(Lead.full_name, lead.full_name) >= R.FUZZY_NAME_SIMILARITY,
        )
    ).all()
    dismissed = set(
        ((lead.contact_check.details or {}) if lead.contact_check else {}).get("not_duplicates", [])
    )
    return [row for row in rows if str(row) not in dismissed]


# ---------------------------------------------------------------------------
# Contact checks, suppression, exclusions
# ---------------------------------------------------------------------------
def suppressed(session: Session, lead: Lead) -> str | None:
    phones = [p for p in (lead.phone_e164, lead.alt_phone_e164) if p]
    conditions = []
    if phones:
        conditions.append(SuppressionEntry.phone_e164.in_(phones))
    if lead.email:
        conditions.append(func.lower(SuppressionEntry.email) == lead.email.lower())
    if not conditions:
        return None
    return session.scalar(select(SuppressionEntry.reason).where(or_(*conditions)).limit(1))


def add_suppression(
    session: Session, *, phone: str | None, email: str | None, reason: str, actor=None
) -> SuppressionEntry | None:
    """Add a phone and/or email to the never-contact list (no error if already there)."""
    if phone is None and email is None:
        return None
    entry = None
    if phone:
        entry = session.scalar(select(SuppressionEntry).where(SuppressionEntry.phone_e164 == phone))
        if entry is None:
            entry = SuppressionEntry(phone_e164=phone, reason=reason)
            session.add(entry)
    if email:
        found = session.scalar(
            select(SuppressionEntry).where(func.lower(SuppressionEntry.email) == email.lower())
        )
        if found is None:
            found = SuppressionEntry(email=email.lower(), reason=reason)
            session.add(found)
        entry = entry or found
    session.flush()
    audit(
        session,
        "suppression_list",
        entry.id,
        "add",
        actor,
        after={"phone": phone, "email": email, "reason": reason},
    )
    return entry


def check_contacts(session: Session, lead: Lead) -> LeadContactCheck:
    phone = parse_lead_phone(lead.phone_e164) if lead.phone_e164 else None
    email = parse_email(lead.email) if lead.email else None
    check = lead.contact_check or LeadContactCheck(lead_id=lead.id)
    details = dict(check.details or {})
    details.pop("email_issue", None)
    details.pop("email_suggestion", None)
    check.phone_valid = phone.valid if phone else False
    check.phone_line_type = phone.line_type if phone else None
    check.email_valid = email.valid if email else False
    if email and not email.valid:
        details["email_issue"] = email.issue
        if email.suggestion:
            details["email_suggestion"] = email.suggestion
    check.checked_at = func.now()
    check.details = details
    if lead.contact_check is None:
        lead.contact_check = check
    return check


def decide_exclusion(
    session: Session, lead: Lead, history: HistorySummary, today: date, check: LeadContactCheck
) -> tuple[str | None, list[str]]:
    """(main reason or None, all reasons) for leaving this lead out of outreach."""
    reasons: list[str] = []
    if lead.do_not_contact or suppressed(session, lead) or history.exclude == "opted_out":
        reasons.append("opted_out")
    if history.exclude and history.exclude != "opted_out":
        reasons.append(history.exclude)
    if history.crm_status in R.ACTIVE_STATUSES or (
        history.next_callback is not None and history.next_callback >= today
    ):
        reasons.append("active_with_counsellor")
    if not check.phone_valid and not check.email_valid:
        reasons.append("no_valid_contact")
    ordered = [r for r in EXCLUSION_ORDER if r in reasons]
    return (ordered[0] if ordered else None), ordered


# ---------------------------------------------------------------------------
# Manual review (possible duplicates)
# ---------------------------------------------------------------------------
def get_lead(session: Session, lead_id: uuid.UUID) -> Lead:
    lead = session.get(Lead, lead_id)
    if lead is None:
        raise NotFoundError("Lead not found.")
    return lead


def manual_merge(session: Session, duplicate: Lead, primary: Lead, actor) -> None:
    if duplicate.id == primary.id:
        raise BadRequestError("A lead cannot be merged into itself.")
    if duplicate.merged_into_lead_id or primary.merged_into_lead_id:
        raise BadRequestError("One of these leads was already merged.")
    for lead in (duplicate, primary):
        if lead.status not in PROCESSABLE:
            raise BadRequestError(f"Lead {lead.id} is already in outreach ({lead.status}).")
    merge_into(session, duplicate, primary, actor, how="manual")


def mark_not_duplicate(session: Session, lead: Lead, other: Lead, actor) -> None:
    for a, b in ((lead, other), (other, lead)):
        check = a.contact_check or LeadContactCheck(lead_id=a.id)
        details: dict[str, Any] = dict(check.details or {})
        details["not_duplicates"] = sorted({*details.get("not_duplicates", []), str(b.id)})
        details["possible_duplicates"] = [
            x for x in details.get("possible_duplicates", []) if x != str(b.id)
        ]
        check.details = details
        if a.contact_check is None:
            a.contact_check = check
    session.flush()
    audit(session, "lead", lead.id, "not_duplicate", actor, after={"other": str(other.id)})
