"""Reports (Part 4): what happened to the leads that arrived in a period.

    summary(session, since, until)
        funnel        arrived -> contacted -> replied -> qualified (Hot / Warm) ->
                      with a counsellor -> enrolled (each a subset of the leads that arrived)
        by_source     the same counts per lead source
        by_tier       current tier of those leads
        counsellors   per counsellor: assigned in the period, contacted, contacted on time,
                      median minutes to first contact, enrolled, open now
        campaigns     per campaign: enrolled, still active, replied, opted out, completed
        outcomes      call outcomes recorded in the period

Test console leads and merged duplicates are left out. Read-only.
"""

from __future__ import annotations

from datetime import datetime
from statistics import median
from typing import Any

from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.orm import Session

from app.models import Assignment, Campaign, CampaignEnrollment, Disposition, Lead, StaffUser
from app.services import console_leads

QUALIFIED_TIERS = ("hot", "warm")


def _real_leads(since: datetime, until: datetime):
    return and_(
        Lead.created_at >= since,
        Lead.created_at < until,
        Lead.merged_into_lead_id.is_(None),
        or_(Lead.lead_source.is_(None), Lead.lead_source != console_leads.TEST_SOURCE),
    )


def _count(condition):
    return func.count(case((condition, 1)))


def _funnel_columns():
    assigned = select(Assignment.lead_id).distinct()
    return (
        func.count(Lead.id).label("arrived"),
        _count(Lead.last_outbound_at.is_not(None)).label("contacted"),
        _count(Lead.last_inbound_at.is_not(None)).label("replied"),
        _count(Lead.current_tier.in_(QUALIFIED_TIERS)).label("qualified"),
        _count(Lead.id.in_(assigned)).label("with_counsellor"),
        _count(Lead.status == "enrolled").label("enrolled"),
    )


FUNNEL = ("arrived", "contacted", "replied", "qualified", "with_counsellor", "enrolled")


def summary(session: Session, since: datetime, until: datetime) -> dict[str, Any]:
    where = _real_leads(since, until)
    row = session.execute(select(*_funnel_columns()).where(where)).one()
    funnel = {name: int(getattr(row, name)) for name in FUNNEL}

    by_source = [
        {"source": r.source or "(none)", **{name: int(getattr(r, name)) for name in FUNNEL}}
        for r in session.execute(
            select(Lead.lead_source.label("source"), *_funnel_columns())
            .where(where)
            .group_by(Lead.lead_source)
            .order_by(func.count(Lead.id).desc())
        )
    ]
    by_tier = {
        (tier or "unscored"): int(n)
        for tier, n in session.execute(
            select(Lead.current_tier, func.count(Lead.id)).where(where).group_by(Lead.current_tier)
        )
    }

    counsellors: dict[Any, dict[str, Any]] = {}
    waits: dict[Any, list[float]] = {}
    for a, name in session.execute(
        select(Assignment, StaffUser.full_name)
        .join(StaffUser, StaffUser.id == Assignment.staff_id)
        .where(Assignment.assigned_at >= since, Assignment.assigned_at < until)
    ):
        c = counsellors.setdefault(
            a.staff_id,
            {"counsellor": name, "assigned": 0, "contacted": 0, "on_time": 0, "enrolled": 0},
        )
        c["assigned"] += 1
        if a.first_contact_at is not None:
            c["contacted"] += 1
            if a.sla_due_at is None or a.first_contact_at <= a.sla_due_at:
                c["on_time"] += 1
            waits.setdefault(a.staff_id, []).append(
                (a.first_contact_at - a.assigned_at).total_seconds() / 60
            )
    enrolled = session.execute(
        select(Disposition.staff_id, func.count(func.distinct(Disposition.lead_id)))
        .where(
            Disposition.created_at >= since,
            Disposition.created_at < until,
            Disposition.disposition.in_(("enrolled", "fee_paid")),
        )
        .group_by(Disposition.staff_id)
    ).all()
    for staff_id, n in enrolled:
        if staff_id in counsellors:
            counsellors[staff_id]["enrolled"] = int(n)
    open_now = dict(
        session.execute(
            select(Assignment.staff_id, func.count(Assignment.id))
            .where(Assignment.status == "active")
            .group_by(Assignment.staff_id)
        ).all()
    )
    counsellor_rows = []
    for staff_id, c in counsellors.items():
        minutes = waits.get(staff_id)
        counsellor_rows.append(
            {
                **c,
                "median_minutes_to_contact": round(median(minutes)) if minutes else None,
                "open_now": int(open_now.get(staff_id, 0)),
            }
        )
    counsellor_rows.sort(key=lambda r: (-r["assigned"], r["counsellor"] or ""))

    campaigns = [
        {
            "campaign_id": cid,
            "name": name,
            "status": status,
            "enrolled": int(total),
            "active": int(active),
            "replied": int(replied),
            "opted_out": int(opted),
            "completed": int(done),
        }
        for cid, name, status, total, active, replied, opted, done in session.execute(
            select(
                Campaign.id,
                Campaign.name,
                Campaign.status,
                func.count(CampaignEnrollment.id),
                _count(CampaignEnrollment.status == "active"),
                _count(CampaignEnrollment.stop_reason == "replied"),
                _count(CampaignEnrollment.stop_reason == "opted_out"),
                _count(CampaignEnrollment.status == "completed"),
            )
            .join(CampaignEnrollment, CampaignEnrollment.campaign_id == Campaign.id)
            .where(CampaignEnrollment.enrolled_at >= since, CampaignEnrollment.enrolled_at < until)
            .group_by(Campaign.id, Campaign.name, Campaign.status)
            .order_by(Campaign.id.desc())
        )
    ]
    outcomes = {
        d: int(n)
        for d, n in session.execute(
            select(Disposition.disposition, func.count(Disposition.id))
            .where(Disposition.created_at >= since, Disposition.created_at < until)
            .group_by(Disposition.disposition)
            .order_by(func.count(Disposition.id).desc())
        )
    }
    return {
        "since": since,
        "until": until,
        "funnel": funnel,
        "by_source": by_source,
        "by_tier": by_tier,
        "counsellors": counsellor_rows,
        "campaigns": campaigns,
        "outcomes": outcomes,
    }
