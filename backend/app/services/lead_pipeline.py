"""Stages 1 and 2 for a set of leads, in order (Steps 12-14):

  1. merge exact duplicates (same phone or email)
  2. read the CRM history and notes            (Step 13; rules, then the AI for the rest)
  3. contact checks, suppression, exclusions   (Step 12)
  4. match the course to a programme            (Step 14)
  5. pre-fill answers known from the notes      (Step 13)
  6. outreach priority, segment, first channel  (Step 14)

Safe to run again (POST /api/v1/leads/process): results are recalculated, nothing is added
twice, and leads already in outreach (in_outreach, engaged ...) are never touched.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, time
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Lead
from app.models.enums import LeadStatus
from app.services import crm_analysis, lead_cleaning, outreach_priority
from app.services.catalogue_service import IST
from app.services.changes import audit
from app.services.course_matching import CourseMatcher
from app.services.lead_parsing import parse_email, parse_lead_phone


@dataclass
class ProcessResult:
    outcomes: dict[str, dict[str, Any]] = field(default_factory=dict)  # lead id -> outcome
    ai_notes_read: int = 0
    ai_errors: int = 0

    def counts(self) -> dict[str, int]:
        result = {"kept": 0, "merged": 0, "excluded": 0, "skipped": 0}
        for outcome in self.outcomes.values():
            result[outcome["outcome"]] = result.get(outcome["outcome"], 0) + 1
        return result


def process_leads(
    session: Session,
    lead_ids: list[uuid.UUID],
    *,
    today: date,
    gateway=None,
    actor=None,
) -> ProcessResult:
    result = ProcessResult()
    leads = list(session.scalars(select(Lead).where(Lead.id.in_(lead_ids)))) if lead_ids else []
    merged = lead_cleaning.merge_exact_duplicates(session, [x for x in leads if _processable(x)])
    for duplicate, primary in merged.items():
        result.outcomes[str(duplicate)] = {"outcome": "merged", "into": str(primary)}

    targets: dict[uuid.UUID, Lead] = {}
    for lead in leads:
        kept_id = merged.get(lead.id, lead.id)
        kept = lead if kept_id == lead.id else session.get(Lead, kept_id)
        if kept is not None and kept.merged_into_lead_id is None:
            targets[kept.id] = kept

    budget = crm_analysis.AiBudget()
    matcher = CourseMatcher(session, gateway)
    for lead in targets.values():
        if not _processable(lead):
            result.outcomes[str(lead.id)] = {
                "outcome": "skipped",
                "reason": f"lead is {lead.status}",
            }
            continue
        result.outcomes[str(lead.id)] = _process_one(session, lead, today, gateway, budget, matcher)
    result.ai_notes_read, result.ai_errors = budget.used, budget.errors
    session.flush()
    audit(
        session,
        "lead_processing",
        today.isoformat(),
        "process",
        actor,
        after={"leads": len(lead_ids), **result.counts(), "ai_notes_read": budget.used},
    )
    return result


def _processable(lead: Lead) -> bool:
    return lead.merged_into_lead_id is None and lead.status in lead_cleaning.PROCESSABLE


def _process_one(session: Session, lead: Lead, today: date, gateway, budget, matcher):
    history = crm_analysis.summarise(lead, today, gateway, budget, session)
    if history.suppress:
        phone = (
            lead.phone_e164 if lead.phone_e164 and parse_lead_phone(lead.phone_e164).valid else None
        )
        email = lead.email if lead.email and parse_email(lead.email).valid else None
        if history.suppress == "wrong_number":
            email = None  # a wrong number says nothing about the email
        lead_cleaning.add_suppression(session, phone=phone, email=email, reason=history.suppress)
        if history.suppress == "opted_out":
            lead.do_not_contact = True
    check = lead_cleaning.check_contacts(session, lead)
    reason, reasons = lead_cleaning.decide_exclusion(session, lead, history, today, check)

    course = matcher.match(lead.course_enquired) if lead.course_enquired else None
    if course is not None and course.programme_code:
        lead.programme_code = course.programme_code
    course_info = course.as_dict() if course is not None else None

    possible = [str(x) for x in lead_cleaning.possible_duplicates(session, lead)]
    details = dict(check.details or {})
    details["possible_duplicates"] = possible
    check.details = details

    outcome: dict[str, Any] = {
        "programme_code": lead.programme_code,
        "possible_duplicates": len(possible),
    }
    if reason:
        lead.status = LeadStatus.EXCLUDED
        lead.exclusion_reason = reason
        lead.outreach_priority = None
        lead.outreach_priority_breakdown = {
            "excluded": reasons,
            "history": history.as_dict(),
            "course_match": course_info,
            "computed_on": today.isoformat(),
        }
        outcome.update(outcome="excluded", reason=reason, reasons=reasons)
        return outcome

    prefilled = crm_analysis.prefill_answers(session, lead, history.signals)
    total, breakdown = outreach_priority.compute(lead, history, check, today, course_info)
    breakdown["history"] = history.as_dict()
    breakdown["prefilled"] = prefilled
    lead.status = LeadStatus.READY
    lead.exclusion_reason = None
    lead.outreach_priority = total
    lead.outreach_priority_breakdown = breakdown
    after = history.signals.contact_after
    lead.next_action_at = (
        datetime.combine(after, time(10, 0), tzinfo=IST) if after and after > today else None
    )
    outcome.update(
        outcome="kept",
        priority=total,
        segment=breakdown["segment"],
        first_channel=breakdown["first_channel"],
        prefilled=prefilled,
    )
    return outcome
