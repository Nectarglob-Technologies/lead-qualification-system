"""Counsellor routing and outcomes (Part 3: roadmap steps 28 and 29).

    route_waiting      (job, every minute) assign every lead that needs a person: tier Hot, or
                       the agent handed the chat over. Picks an active, available counsellor
                       who handles the programme and speaks the language, with the fewest open
                       leads (under their maximum). Deadline: ASSIGNMENT_SLA_MINUTES.
    reassign_overdue   (same job) no first outcome by the deadline -> another counsellor
    assign             manual assignment / reassignment by a manager or admin
    record_outcome     a counsellor records what happened (connected, enrolled, call back ...)
    revisit_due        (job, daily 08:00 IST) "revisit on" dates reached -> back to AI nurture
    my_leads           a counsellor's queue (managers: everyone's, or one counsellor's)

Assignment stops the lead's campaigns (the AI no longer contacts it on its own). The agent
still answers if the student writes. CRM write-back stays off.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import BadRequestError, ForbiddenError, NotFoundError
from app.models import (
    Assignment,
    Callback,
    CampaignEnrollment,
    Conversation,
    Disposition,
    Lead,
    LeadContactCheck,
    StaffUser,
)
from app.models.enums import (
    AssignmentStatus,
    CallbackStatus,
    DispositionType,
    LeadStatus,
    StaffRole,
)
from app.services import console_leads
from app.services.changes import audit

logger = logging.getLogger("app.routing")
IST = ZoneInfo("Asia/Kolkata")
NOT_ROUTABLE = (LeadStatus.CLOSED, LeadStatus.ENROLLED, LeadStatus.EXCLUDED)
ROUTE_PER_RUN = 100

# What each outcome does to the lead and its assignment
CLOSE_WITH = {
    DispositionType.NOT_INTERESTED: "not_interested",
    DispositionType.ENROLLED_ELSEWHERE: "enrolled_elsewhere",
    DispositionType.NOT_ELIGIBLE: "not_eligible",
    DispositionType.WRONG_NUMBER: "wrong_number",
}
ENROL_WITH = (DispositionType.ENROLLED, DispositionType.FEE_PAID)
KEEP_OPEN = (
    DispositionType.CONNECTED,
    DispositionType.NO_ANSWER,
    DispositionType.APPLICATION_STARTED,
    DispositionType.CALL_BACK_LATER,
)


def _now() -> datetime:
    return datetime.now(UTC)


def _language(lead: Lead) -> str | None:
    value = (lead.preferred_language or "").strip().lower()
    if not value:
        return None
    return "hi" if value.startswith("hi") else value[:2]


# ---------------------------------------------------------------------------------------
# Choosing a counsellor
# ---------------------------------------------------------------------------------------
def open_counts(session: Session) -> dict[uuid.UUID, int]:
    return dict(
        session.execute(
            select(Assignment.staff_id, func.count())
            .where(Assignment.status == AssignmentStatus.ACTIVE)
            .group_by(Assignment.staff_id)
        ).all()
    )


@dataclass
class Choice:
    staff: StaffUser
    reason: str


def choose_counsellor(
    session: Session, lead: Lead, *, exclude: set[uuid.UUID] | None = None
) -> Choice | None:
    exclude = exclude or set()
    counts = open_counts(session)
    staff = [
        s
        for s in session.scalars(
            select(StaffUser).where(
                StaffUser.role == StaffRole.COUNSELLOR,
                StaffUser.is_active.is_(True),
                StaffUser.is_available.is_(True),
            )
        )
        if s.id not in exclude and counts.get(s.id, 0) < (s.max_open_leads or 0)
    ]
    programme = lead.programme_code
    by_programme = [
        s for s in staff if not programme or not s.programme_codes or programme in s.programme_codes
    ]
    if not by_programme:
        return None
    language = _language(lead)
    by_language = [s for s in by_programme if not language or language in (s.languages or [])]
    pool, reason = (
        (by_language, "language_match") if by_language else (by_programme, "programme_match")
    )
    if language is None:
        reason = "load_balance"
    best = min(pool, key=lambda s: (counts.get(s.id, 0), s.full_name or "", str(s.id)))
    return Choice(best, reason)


# ---------------------------------------------------------------------------------------
# Assigning
# ---------------------------------------------------------------------------------------
def _stop_campaigns(session: Session, lead: Lead) -> int:
    rows = session.scalars(
        select(CampaignEnrollment).where(
            CampaignEnrollment.lead_id == lead.id, CampaignEnrollment.status == "active"
        )
    ).all()
    for enrollment in rows:
        enrollment.status = "stopped"
        enrollment.stop_reason = "assigned"
        enrollment.next_step_at = None
    return len(rows)


def active_assignment(session: Session, lead_id: uuid.UUID) -> Assignment | None:
    return session.scalar(
        select(Assignment)
        .where(Assignment.lead_id == lead_id, Assignment.status == AssignmentStatus.ACTIVE)
        .order_by(Assignment.id.desc())
        .limit(1)
    )


def _assign(
    session: Session,
    lead: Lead,
    staff: StaffUser,
    *,
    reason: str,
    settings: Settings,
    actor=None,
    previous: Assignment | None = None,
) -> Assignment:
    now = _now()
    if previous is not None:
        previous.status = AssignmentStatus.REASSIGNED
    assignment = Assignment(
        lead_id=lead.id,
        staff_id=staff.id,
        assigned_at=now,
        assignment_reason=reason,
        tier_at_assignment=lead.current_tier,
        sla_due_at=now + timedelta(minutes=settings.assignment_sla_minutes),
        status=AssignmentStatus.ACTIVE,
        reassigned_from=previous.id if previous else None,
    )
    session.add(assignment)
    before = {
        "assigned_to": str(lead.assigned_to) if lead.assigned_to else None,
        "status": lead.status,
    }
    lead.assigned_to = staff.id
    lead.status = LeadStatus.WITH_COUNSELLOR
    stopped = _stop_campaigns(session, lead)
    session.flush()
    if previous is None:
        from app.services import handoff_service

        handoff_service.announce(session, lead, staff, assignment, settings=settings)
    audit(
        session,
        "lead",
        lead.id,
        "assign" if previous is None else "reassign",
        actor,
        before=before,
        after={
            "assigned_to": str(staff.id),
            "counsellor": staff.full_name,
            "reason": reason,
            "assignment_id": assignment.id,
            "campaigns_stopped": stopped,
        },
    )
    return assignment


def needs_person_query(*, lock: bool = True, lead_ids: set[uuid.UUID] | None = None):
    """Hot, warm after qualification, or leads whose student asked for a person."""
    handed_over = select(Conversation.lead_id).where(
        Conversation.status == "open",
        Conversation.agent_state["stage"].astext == "handover",
    )
    finished = select(Conversation.lead_id).where(
        Conversation.status == "open",
        Conversation.agent_state["stage"].astext == "done",
    )
    query = (
        select(Lead)
        .where(
            Lead.assigned_to.is_(None),
            Lead.merged_into_lead_id.is_(None),
            Lead.do_not_contact.is_(False),
            Lead.status.not_in([str(s) for s in NOT_ROUTABLE]),
            or_(Lead.lead_source.is_(None), Lead.lead_source != console_leads.TEST_SOURCE),
            or_(
                Lead.current_tier == "hot",
                Lead.id.in_(handed_over),
                (Lead.current_tier == "warm") & Lead.id.in_(finished),
            ),
        )
        .order_by(Lead.current_score.desc().nulls_last(), Lead.updated_at)
        .limit(ROUTE_PER_RUN)
    )
    if lead_ids is not None:
        query = query.where(Lead.id.in_(lead_ids))
    return query.with_for_update(skip_locked=True) if lock else query


@dataclass
class RoutingResult:
    assigned: int = 0
    waiting: int = 0  # needed a person, but no counsellor was free
    reassigned: int = 0
    overdue_kept: int = 0

    def as_dict(self) -> dict[str, int]:
        return dict(self.__dict__)


def route_waiting(session: Session, *, settings: Settings, result: RoutingResult) -> None:
    for lead in session.scalars(needs_person_query()).all():
        choice = choose_counsellor(session, lead)
        if choice is None:
            result.waiting += 1
            continue
        _assign(session, lead, choice.staff, reason=choice.reason, settings=settings)
        result.assigned += 1


def route_leads(
    session: Session, lead_ids: set[uuid.UUID] | list[uuid.UUID], *, settings: Settings
) -> RoutingResult:
    """Assign newly scored leads immediately, without waiting for the minute routing job."""
    result = RoutingResult()
    if not settings.routing_enabled or not lead_ids:
        return result
    candidates = session.scalars(needs_person_query(lock=True, lead_ids=set(lead_ids))).all()
    for lead in candidates:
        choice = choose_counsellor(session, lead)
        if choice is None:
            result.waiting += 1
            continue
        _assign(session, lead, choice.staff, reason=choice.reason, settings=settings)
        result.assigned += 1
    return result


def reassign_from_inactive(session: Session, *, settings: Settings, result: RoutingResult) -> None:
    """Move open assignments from deactivated counsellors when another is available."""
    rows = session.scalars(
        select(Assignment)
        .join(StaffUser, StaffUser.id == Assignment.staff_id)
        .where(Assignment.status == AssignmentStatus.ACTIVE, StaffUser.is_active.is_(False))
        .with_for_update(of=Assignment, skip_locked=True)
    ).all()
    for assignment in rows:
        lead = session.get(Lead, assignment.lead_id)
        choice = choose_counsellor(session, lead, exclude={assignment.staff_id})
        if choice is None:
            result.waiting += 1
            continue
        _assign(
            session,
            lead,
            choice.staff,
            reason="reassigned_inactive",
            settings=settings,
            previous=assignment,
        )
        result.reassigned += 1


def reassign_overdue(
    session: Session, *, settings: Settings, result: RoutingResult, now: datetime | None = None
) -> None:
    now = now or _now()
    overdue = session.scalars(
        select(Assignment)
        .where(
            Assignment.status == AssignmentStatus.ACTIVE,
            Assignment.first_contact_at.is_(None),
            Assignment.sla_due_at < now,
        )
        .with_for_update(skip_locked=True)
    ).all()
    for assignment in overdue:
        lead = session.get(Lead, assignment.lead_id)
        tried = set(
            session.scalars(select(Assignment.staff_id).where(Assignment.lead_id == lead.id))
        )
        choice = choose_counsellor(session, lead, exclude=tried)
        if choice is None:
            # nobody else is free: keep it, give the same counsellor a new deadline
            assignment.sla_due_at = now + timedelta(minutes=settings.assignment_sla_minutes)
            result.overdue_kept += 1
            audit(session, "lead", lead.id, "sla_missed_no_one_free", None,
                  after={"assignment_id": assignment.id})  # fmt: skip
            continue
        _assign(
            session,
            lead,
            choice.staff,
            reason="reassigned_sla",
            settings=settings,
            previous=assignment,
        )
        result.reassigned += 1


def run_routing(session: Session, *, settings: Settings) -> RoutingResult:
    """The routing job: overdue first (frees the deadline), then waiting leads. Commits."""
    result = RoutingResult()
    if not settings.routing_enabled:
        return result
    reassign_from_inactive(session, settings=settings, result=result)
    reassign_overdue(session, settings=settings, result=result)
    session.commit()
    route_waiting(session, settings=settings, result=result)
    session.commit()
    return result


def assign(session: Session, lead_id: uuid.UUID, staff_id: uuid.UUID, *, settings: Settings,
           actor) -> Assignment:  # fmt: skip
    """A manager / admin assigns (or moves) a lead to a counsellor."""
    lead = session.get(Lead, lead_id, with_for_update=True)
    if lead is None or console_leads.is_test(lead):
        raise NotFoundError("Lead not found.")
    if lead.merged_into_lead_id or lead.status in NOT_ROUTABLE:
        raise BadRequestError(f"This lead is {lead.status}; it can't be assigned.")
    staff = session.get(StaffUser, staff_id)
    if staff is None or not staff.is_active or staff.role != StaffRole.COUNSELLOR:
        raise BadRequestError("Choose an active counsellor.")
    current = active_assignment(session, lead.id)
    if current is not None and current.staff_id == staff.id:
        raise BadRequestError("The lead is already assigned to this counsellor.")
    return _assign(
        session, lead, staff, reason="manual", settings=settings, actor=actor, previous=current
    )


# ---------------------------------------------------------------------------------------
# Outcomes
# ---------------------------------------------------------------------------------------
def can_work_on(user: StaffUser, lead: Lead) -> bool:
    return user.role in (StaffRole.ADMIN, StaffRole.MANAGER) or lead.assigned_to == user.id


def get_lead_for(session: Session, lead_id: uuid.UUID, user: StaffUser) -> Lead:
    lead = session.get(Lead, lead_id)
    if lead is None or console_leads.is_test(lead):
        raise NotFoundError("Lead not found.")
    if not can_work_on(user, lead):
        raise ForbiddenError("This lead is not assigned to you.")
    return lead


def record_outcome(
    session: Session,
    lead_id: uuid.UUID,
    user: StaffUser,
    *,
    disposition: str,
    notes: str | None = None,
    revisit_on: date | None = None,
    callback_at: datetime | None = None,
    score_feedback: str | None = None,
) -> Disposition:
    lead = session.get(Lead, lead_id, with_for_update=True)
    if lead is None or console_leads.is_test(lead):
        raise NotFoundError("Lead not found.")
    if not can_work_on(user, lead):
        raise ForbiddenError("This lead is not assigned to you.")
    if disposition not in set(DispositionType):
        raise BadRequestError(f"Unknown outcome '{disposition}'.")
    now = _now()
    today = now.astimezone(IST).date()
    if disposition == DispositionType.REVISIT_LATER and (not revisit_on or revisit_on <= today):
        raise BadRequestError("Choose a future date for 'revisit later'.")
    if disposition == DispositionType.CALL_BACK_LATER and (not callback_at or callback_at <= now):
        raise BadRequestError("Choose a future date and time for the call back.")

    row = Disposition(
        lead_id=lead.id,
        staff_id=user.id,
        disposition=disposition,
        notes=(notes or "").strip() or None,
        revisit_on=revisit_on if disposition == DispositionType.REVISIT_LATER else None,
        score_feedback=score_feedback,
    )
    session.add(row)
    assignment = active_assignment(session, lead.id)
    if assignment is not None and assignment.first_contact_at is None:
        assignment.first_contact_at = now  # the deadline is met
    before = {
        "status": lead.status,
        "assigned_to": str(lead.assigned_to) if lead.assigned_to else None,
    }

    # pending callbacks are done once the counsellor records an outcome
    for callback in session.scalars(
        select(Callback).where(
            Callback.lead_id == lead.id, Callback.status == CallbackStatus.PENDING
        )
    ):
        callback.status = CallbackStatus.DONE

    if disposition in ENROL_WITH:
        lead.status = LeadStatus.ENROLLED
        lead.close_reason = None
        _finish(assignment)
    elif disposition in CLOSE_WITH:
        lead.status = LeadStatus.CLOSED
        lead.close_reason = CLOSE_WITH[disposition]
        if disposition == DispositionType.WRONG_NUMBER:
            check = session.get(LeadContactCheck, lead.id)
            if check is None:
                check = LeadContactCheck(lead_id=lead.id)
                session.add(check)
            check.phone_valid = False
        _finish(assignment)
    elif disposition == DispositionType.REVISIT_LATER:
        lead.status = LeadStatus.NURTURE
        lead.assigned_to = None
        lead.next_action_at = datetime.combine(revisit_on, time(9, 0), IST).astimezone(UTC)
        _finish(assignment)
    elif disposition == DispositionType.CALL_BACK_LATER:
        session.add(
            Callback(
                lead_id=lead.id,
                staff_id=lead.assigned_to or user.id,
                due_at=callback_at,
                requested_via="counsellor",
                status=CallbackStatus.PENDING,
                created_by_agent=False,
            )
        )
        lead.next_action_at = callback_at
    # connected / no answer / application started: the assignment stays open
    session.flush()
    audit(
        session,
        "lead",
        lead.id,
        "outcome",
        user,
        before=before,
        after={
            "disposition": disposition,
            "status": lead.status,
            "revisit_on": revisit_on.isoformat() if row.revisit_on else None,
            "callback_at": callback_at.isoformat() if callback_at else None,
        },
    )
    return row


def _finish(assignment: Assignment | None) -> None:
    if assignment is not None:
        assignment.status = AssignmentStatus.COMPLETED


def revisit_due(session: Session, *, now: datetime | None = None) -> int:
    """'Revisit on' reached: the lead is open for AI nurture campaigns again. Commits."""
    now = now or _now()
    leads = session.scalars(
        select(Lead).where(
            Lead.status == LeadStatus.NURTURE,
            Lead.assigned_to.is_(None),
            Lead.next_action_at.is_not(None),
            Lead.next_action_at <= now,
        )
    ).all()
    for lead in leads:
        lead.next_action_at = None
        audit(session, "lead", lead.id, "revisit_due", None, after={"status": lead.status})
    session.commit()
    return len(leads)


def mark_missed_callbacks(
    session: Session, *, now: datetime | None = None, grace_hours: int = 24
) -> int:
    """Callbacks more than a day past due with no outcome: missed (shown to managers)."""
    now = now or _now()
    rows = session.scalars(
        select(Callback).where(
            Callback.status == CallbackStatus.PENDING,
            Callback.due_at < now - timedelta(hours=grace_hours),
        )
    ).all()
    for callback in rows:
        callback.status = CallbackStatus.MISSED
    session.flush()
    return len(rows)


# ---------------------------------------------------------------------------------------
# The queue
# ---------------------------------------------------------------------------------------
TIER_ORDER = {"hot": 0, "warm": 1, "nurture": 2, "cold": 3, "disqualified": 4}


def my_leads(
    session: Session, user: StaffUser, *, staff_id: uuid.UUID | None = None
) -> list[dict[str, Any]]:
    """Active assignments, most urgent first (tier, then deadline, then score)."""
    query = (
        select(Assignment, Lead, StaffUser.full_name)
        .join(Lead, Lead.id == Assignment.lead_id)
        .join(StaffUser, StaffUser.id == Assignment.staff_id)
        .where(Assignment.status == AssignmentStatus.ACTIVE)
    )
    if user.role == StaffRole.COUNSELLOR:
        query = query.where(Assignment.staff_id == user.id)
    elif staff_id is not None:
        query = query.where(Assignment.staff_id == staff_id)
    rows = session.execute(query).all()
    lead_ids = [lead.id for _a, lead, _n in rows]
    from app.services.handoff_service import unread_counts

    unread = unread_counts(session, lead_ids)
    callbacks: dict[uuid.UUID, datetime] = {}
    if lead_ids:
        for lead_id, due in session.execute(
            select(Callback.lead_id, func.min(Callback.due_at))
            .where(Callback.lead_id.in_(lead_ids), Callback.status == CallbackStatus.PENDING)
            .group_by(Callback.lead_id)
        ):
            callbacks[lead_id] = due
    now = _now()
    items = [
        {
            "assignment_id": a.id,
            "lead_id": lead.id,
            "full_name": lead.full_name,
            "phone": lead.phone_e164,
            "email": lead.email,
            "programme_code": lead.programme_code,
            "course_enquired": lead.course_enquired,
            "tier": lead.current_tier,
            "score": float(lead.current_score) if lead.current_score is not None else None,
            "status": lead.status,
            "counsellor": counsellor,
            "assigned_at": a.assigned_at,
            "reason": a.assignment_reason,
            "sla_due_at": a.sla_due_at,
            "first_contact_at": a.first_contact_at,
            "overdue": a.first_contact_at is None
            and a.sla_due_at is not None
            and a.sla_due_at < now,
            "next_callback_at": callbacks.get(lead.id),
            "summary": lead.ai_summary,
            "unread": unread.get(lead.id, 0),
        }
        for a, lead, counsellor in rows
    ]
    items.sort(
        key=lambda i: (
            0 if i["overdue"] else 1,
            0 if i["next_callback_at"] and i["next_callback_at"] <= now else 1,
            TIER_ORDER.get(i["tier"] or "", 9),
            i["sla_due_at"] or now + timedelta(days=365),
            -(i["score"] or 0),
        )
    )
    return items
