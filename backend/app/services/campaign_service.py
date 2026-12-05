"""Campaigns (Step 22): launch, pause, resume, and the tick that moves leads through the cadence.

    launch / pause / resume   an admin starts a draft campaign, pauses or resumes it
    tick                      every minute (background job): for each running campaign
                                1. ends it when ends_at has passed
                                2. enrols new leads that match the segment, up to the daily
                                   lead limit (control-group leads are set aside, never
                                   contacted)
                                3. sends each due step, inside the step's hours (India time),
                                   through the existing safe sending (WhatsApp template /
                                   email invitation)
    stats                     counts for the Campaigns page

A lead's enrolment stops as soon as the student replies, opts out, gets "do not contact",
is assigned to a counsellor or is closed / enrolled. After the last step a lead that never
replied becomes Unresponsive (after a 2-day grace period for a late reply).

Leads are never enrolled when: merged, test console leads, do not contact, suppressed,
excluded / closed / enrolled / with a counsellor, assigned, or active in another campaign.

tick commits per campaign and per due enrolment (a send boundary); the rest only flush.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import AppError, BadRequestError
from app.models import (
    Cadence,
    CadenceStep,
    Campaign,
    CampaignEnrollment,
    Lead,
    LeadContactCheck,
    MessageTemplate,
    Touchpoint,
)
from app.models.enums import CampaignStatus, LeadStatus
from app.services import console_leads, lead_cleaning
from app.services.campaign_rules import (
    CHANNELS_READY,
    DEFAULT_STATUSES,
    IST,
    NEVER_ENROL,
    as_list,
    in_control_group,
    in_window,
    next_window,
    segment_problems,
    step_time,
)
from app.services.changes import audit

logger = logging.getLogger("app.campaigns")
ACTIVE, STOPPED, COMPLETED = "active", "stopped", "completed"
GRACE_AFTER_LAST_STEP = timedelta(days=2)
DUE_PER_TICK = 200


def _now() -> datetime:
    return datetime.now(UTC)


# ---------------------------------------------------------------------------------------
# Segment
# ---------------------------------------------------------------------------------------
def candidate_query(campaign: Campaign, *, today: date):
    """Leads that match the segment and may be enrolled (checks that need SQL only)."""
    segment = campaign.segment_filter or {}
    statuses = as_list(segment.get("status")) or [str(s) for s in DEFAULT_STATUSES]
    in_a_campaign = select(CampaignEnrollment.lead_id).where(
        or_(
            CampaignEnrollment.campaign_id == campaign.id,  # never twice in the same campaign
            CampaignEnrollment.status == ACTIVE,  # nor while active in another one
        )
    )
    query = select(Lead).where(
        Lead.merged_into_lead_id.is_(None),
        Lead.do_not_contact.is_(False),
        Lead.assigned_to.is_(None),
        Lead.status.in_(statuses),
        Lead.status.not_in([str(s) for s in NEVER_ENROL]),
        Lead.id.not_in(in_a_campaign),
        # "revisit on" a future date: not before that date (Part 3)
        or_(Lead.next_action_at.is_(None), Lead.next_action_at <= func.now()),
        or_(Lead.lead_source.is_(None), Lead.lead_source != console_leads.TEST_SOURCE),
    )
    if codes := as_list(segment.get("programme_code")):
        query = query.where(Lead.programme_code.in_([c.upper() for c in codes]))
    if words := as_list(segment.get("course_enquired")):
        query = query.where(or_(*(Lead.course_enquired.ilike(f"%{w}%") for w in words)))
    if words := as_list(segment.get("lead_source")):
        query = query.where(or_(*(Lead.lead_source.ilike(f"%{w}%") for w in words)))
    if "min_priority" in segment:
        query = query.where(Lead.outreach_priority >= int(segment["min_priority"]))
    if tiers := as_list(segment.get("tier")):
        query = query.where(Lead.current_tier.in_(tiers))
    if languages := as_list(segment.get("preferred_language")):
        query = query.where(Lead.preferred_language.in_(languages))
    if cities := as_list(segment.get("city")):
        query = query.where(func.lower(Lead.city).in_([c.lower() for c in cities]))
    if "enquired_within_days" in segment:
        since = today - timedelta(days=int(segment["enquired_within_days"]))
        query = query.where(Lead.enquiry_date >= since)
    if channels := as_list(segment.get("first_channel")):
        query = query.where(Lead.outreach_priority_breakdown["first_channel"].astext.in_(channels))
    return query.order_by(
        Lead.outreach_priority.desc().nulls_last(), Lead.enquiry_date.desc().nulls_last(), Lead.id
    )


# ---------------------------------------------------------------------------------------
# Launch / pause / resume
# ---------------------------------------------------------------------------------------
def _steps(session: Session, cadence_id: int) -> list[CadenceStep]:
    return list(
        session.scalars(
            select(CadenceStep)
            .where(CadenceStep.cadence_id == cadence_id)
            .order_by(CadenceStep.step_no)
        )
    )


def launch_problems(session: Session, campaign: Campaign) -> list[str]:
    problems = segment_problems(campaign.segment_filter or {})
    cadence = session.get(Cadence, campaign.cadence_id)
    if cadence is None or not cadence.is_active:
        problems.append("the campaign's cadence is missing or not active")
        return problems
    steps = _steps(session, cadence.id)
    if not steps:
        problems.append(f"cadence '{cadence.name}' has no steps")
    usable = [s for s in steps if s.channel in CHANNELS_READY]
    if steps and not usable:
        problems.append("the cadence has only SMS / voice steps, which are not available yet")
    for step in usable:
        approved = session.scalar(
            select(MessageTemplate.id).where(
                MessageTemplate.code == step.template_code,
                MessageTemplate.channel == step.channel,
                MessageTemplate.approval_status == "approved",
                MessageTemplate.is_active.is_(True),
            )
        )
        if approved is None:
            problems.append(
                f"step {step.step_no}: no approved {step.channel} template '{step.template_code}'"
            )
    if campaign.ends_at and campaign.ends_at <= _now():
        problems.append("ends_at is in the past")
    return problems


def launch(session: Session, campaign: Campaign, actor) -> Campaign:
    if campaign.status != CampaignStatus.DRAFT:
        raise BadRequestError(
            f"Only a draft campaign can be launched (this one is {campaign.status})."
        )
    problems = launch_problems(session, campaign)
    if problems:
        raise BadRequestError("The campaign can't be launched: " + "; ".join(problems) + ".")
    campaign.status = CampaignStatus.RUNNING
    campaign.starts_at = campaign.starts_at or _now()
    session.flush()
    audit(session, "campaign", campaign.id, "launch", actor, after={"status": "running"})
    return campaign


def pause(session: Session, campaign: Campaign, actor) -> Campaign:
    if campaign.status != CampaignStatus.RUNNING:
        raise BadRequestError(
            f"Only a running campaign can be paused (this one is {campaign.status})."
        )
    campaign.status = CampaignStatus.PAUSED
    session.flush()
    audit(session, "campaign", campaign.id, "pause", actor, after={"status": "paused"})
    return campaign


def resume(session: Session, campaign: Campaign, actor) -> Campaign:
    if campaign.status != CampaignStatus.PAUSED:
        raise BadRequestError(
            f"Only a paused campaign can be resumed (this one is {campaign.status})."
        )
    if campaign.ends_at and campaign.ends_at <= _now():
        raise BadRequestError("The campaign's end date has passed.")
    campaign.status = CampaignStatus.RUNNING
    session.flush()
    audit(session, "campaign", campaign.id, "resume", actor, after={"status": "running"})
    return campaign


# ---------------------------------------------------------------------------------------
# The tick
# ---------------------------------------------------------------------------------------
@dataclass
class TickResult:
    campaigns: int = 0
    enrolled: int = 0
    control: int = 0
    sent: int = 0
    skipped: int = 0
    stopped: int = 0
    completed: int = 0

    def as_dict(self) -> dict[str, int]:
        return dict(self.__dict__)


def _ist_day_start(now: datetime) -> datetime:
    return datetime.combine(now.astimezone(IST).date(), time(0, 0), IST).astimezone(UTC)


def _enrol(session: Session, campaign: Campaign, steps, now: datetime, result: TickResult) -> None:
    today_count = session.scalar(
        select(func.count(CampaignEnrollment.id)).where(
            CampaignEnrollment.campaign_id == campaign.id,
            CampaignEnrollment.enrolled_at >= _ist_day_start(now),
        )
    )
    room = (campaign.daily_lead_limit or 1000) - today_count
    if room <= 0 or not steps:
        return
    first = steps[0]
    for lead in session.scalars(
        candidate_query(campaign, today=now.astimezone(IST).date()).limit(room * 2)
    ):
        if room <= 0:
            break
        if lead_cleaning.suppressed(session, lead):
            continue
        control = bool(campaign.is_pilot) and in_control_group(
            campaign.id, lead.id, campaign.control_group_pct
        )
        enrollment = CampaignEnrollment(
            campaign_id=campaign.id,
            lead_id=lead.id,
            cadence_id=campaign.cadence_id,
            current_step=0,
            status=STOPPED if control else ACTIVE,
            stop_reason="control_group" if control else None,
            enrolled_at=now,
            next_step_at=None if control else step_time(now, first, now=now),
        )
        session.add(enrollment)
        lead.campaign_id = campaign.id
        lead.is_control_group = control
        if not control and lead.status in (LeadStatus.NEW, LeadStatus.READY, LeadStatus.NURTURE):
            lead.status = LeadStatus.IN_OUTREACH
        room -= 1
        result.control += control
        result.enrolled += not control
    session.flush()


def stop_reason(session: Session, enrollment: CampaignEnrollment, lead: Lead) -> str | None:
    """Why this enrolment must stop now (None = carry on)."""
    if lead.merged_into_lead_id:
        return "merged"
    if lead.do_not_contact:
        return "opted_out"
    if lead.assigned_to or lead.status == LeadStatus.WITH_COUNSELLOR:
        return "assigned"
    if lead.status in (LeadStatus.CLOSED, LeadStatus.ENROLLED, LeadStatus.EXCLUDED):
        return f"lead_{lead.status}"
    if lead.last_inbound_at and lead.last_inbound_at >= enrollment.enrolled_at:
        return "replied"
    check = session.get(LeadContactCheck, lead.id)
    if check is not None and check.phone_valid is False and check.email_valid is False:
        return "wrong_contact"
    if lead_cleaning.suppressed(session, lead):
        return "opted_out"
    return None


def _condition_ok(session: Session, lead: Lead, step: CadenceStep) -> str | None:
    """None = the step may run; otherwise why it is skipped."""
    if step.channel not in CHANNELS_READY:
        return f"{step.channel} is not available yet"
    requires = (step.condition or {}).get("requires")
    check = session.get(LeadContactCheck, lead.id)
    if step.channel == "whatsapp" and not lead.phone_e164:
        return "no phone number"
    if step.channel == "email" and not lead.email:
        return "no email address"
    if requires == "phone_valid" and check is not None and check.phone_valid is False:
        return "phone number is not valid"
    if requires == "whatsapp_available" and check is not None and check.whatsapp_available is False:
        return "the number is not on WhatsApp"
    if requires == "email_valid" and check is not None and check.email_valid is False:
        return "email address is not valid"
    return None


def _send(session: Session, lead: Lead, step: CadenceStep, settings: Settings) -> None:
    if step.channel == "whatsapp":
        from app.services import conversation_service

        conversation_service.send_whatsapp_template(
            session, lead.id, step.template_code, settings=settings
        )
    else:
        from app.services import email_service

        email_service.queue_invitation(session, lead.id, step.template_code, settings=settings)


def _advance(enrollment: CampaignEnrollment, steps, now: datetime) -> None:
    enrollment.current_step += 1
    if enrollment.current_step < len(steps):
        enrollment.next_step_at = step_time(
            enrollment.enrolled_at, steps[enrollment.current_step], now=now
        )
    else:
        enrollment.next_step_at = now + GRACE_AFTER_LAST_STEP  # time for a late reply


def _run_enrollment(session, enrollment, steps, settings, now, result: TickResult) -> None:
    lead = session.get(Lead, enrollment.lead_id, with_for_update=True)
    reason = stop_reason(session, enrollment, lead)
    if reason:
        enrollment.status = STOPPED
        enrollment.stop_reason = reason
        enrollment.next_step_at = None
        result.stopped += 1
        return
    if enrollment.current_step >= len(steps):
        enrollment.status = COMPLETED
        enrollment.completed_at = now
        enrollment.next_step_at = None
        if lead.status == LeadStatus.IN_OUTREACH:
            lead.status = LeadStatus.UNRESPONSIVE
        result.completed += 1
        return
    step = steps[enrollment.current_step]
    if not in_window(now, step):
        enrollment.next_step_at = next_window(now, step)
        return
    skip = _condition_ok(session, lead, step)
    if skip is None:
        try:
            with session.begin_nested():
                _send(session, lead, step, settings)
            result.sent += 1
        except AppError as error:  # no consent, template missing, channel off ...
            skip = error.message
    if skip:
        result.skipped += 1
        audit(
            session,
            "campaign_enrollment",
            enrollment.id,
            "step_skipped",
            None,
            after={"step_no": step.step_no, "channel": step.channel, "reason": skip[:300]},
        )
    _advance(enrollment, steps, now)


def tick(session: Session, *, settings: Settings, now: datetime | None = None) -> TickResult:
    """One round over every running campaign. Commits as it goes."""
    now = now or _now()
    result = TickResult()
    campaigns = list(
        session.scalars(select(Campaign).where(Campaign.status == CampaignStatus.RUNNING))
    )
    for campaign in campaigns:
        result.campaigns += 1
        if campaign.starts_at and campaign.starts_at > now:
            continue
        if campaign.ends_at and campaign.ends_at <= now:
            campaign.status = CampaignStatus.COMPLETED
            audit(session, "campaign", campaign.id, "complete", None, after={"reason": "ends_at"})
            session.commit()
            continue
        steps = _steps(session, campaign.cadence_id)
        _enrol(session, campaign, steps, now, result)
        session.commit()
        due = session.scalars(
            select(CampaignEnrollment)
            .where(
                CampaignEnrollment.campaign_id == campaign.id,
                CampaignEnrollment.status == ACTIVE,
                CampaignEnrollment.next_step_at <= now,
            )
            .order_by(CampaignEnrollment.next_step_at)
            .limit(DUE_PER_TICK)
            .with_for_update(skip_locked=True)
        ).all()
        for enrollment in due:
            _run_enrollment(session, enrollment, steps, settings, now, result)
            session.commit()
    return result


# ---------------------------------------------------------------------------------------
# Stats
# ---------------------------------------------------------------------------------------
def stats(session: Session, campaign: Campaign) -> dict[str, Any]:
    by_status = dict(
        session.execute(
            select(CampaignEnrollment.status, func.count())
            .where(CampaignEnrollment.campaign_id == campaign.id)
            .group_by(CampaignEnrollment.status)
        ).all()
    )
    by_reason = dict(
        session.execute(
            select(CampaignEnrollment.stop_reason, func.count())
            .where(
                CampaignEnrollment.campaign_id == campaign.id,
                CampaignEnrollment.stop_reason.is_not(None),
            )
            .group_by(CampaignEnrollment.stop_reason)
        ).all()
    )
    lead_ids = select(CampaignEnrollment.lead_id).where(
        CampaignEnrollment.campaign_id == campaign.id
    )
    since = campaign.starts_at or campaign.created_at
    sends = dict(
        session.execute(
            select(Touchpoint.status, func.count())
            .where(
                Touchpoint.lead_id.in_(lead_ids),
                Touchpoint.direction == "outbound",
                Touchpoint.created_at >= since,
            )
            .group_by(Touchpoint.status)
        ).all()
    )
    tiers = dict(
        session.execute(
            select(Lead.current_tier, func.count())
            .where(Lead.id.in_(lead_ids), Lead.is_control_group.is_(False))
            .group_by(Lead.current_tier)
        ).all()
    )
    control = by_reason.get("control_group", 0)
    enrolled = sum(by_status.values())
    return {
        "enrolled": enrolled - control,
        "control_group": control,
        "active": by_status.get(ACTIVE, 0),
        "completed": by_status.get(COMPLETED, 0),
        "stopped": by_status.get(STOPPED, 0) - control,
        "replied": by_reason.get("replied", 0),
        "stop_reasons": {k: v for k, v in by_reason.items() if k != "control_group"},
        "messages": sends,
        "tiers": {(k or "not_scored"): v for k, v in tiers.items()},
    }


def enrollments(session: Session, campaign: Campaign, limit: int = 200):
    return session.execute(
        select(CampaignEnrollment, Lead.full_name, Lead.current_tier)
        .join(Lead, Lead.id == CampaignEnrollment.lead_id)
        .where(CampaignEnrollment.campaign_id == campaign.id)
        .order_by(CampaignEnrollment.id.desc())
        .limit(limit)
    ).all()
