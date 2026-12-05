"""Outreach priority, Stage 2 (Step 14): who to contact first. 0-100, with a breakdown.

Decides contact ORDER only; it is separate from the BANT qualification score.
Points (walkthrough section 6, settings in lead_rules.py):
  recency      0-3 months 40, 3-12 months 25, older 10
  source       website / brochure / walk-in 25, ads 15, portal / bulk 5
  disposition  callback or missed follow-up 25, objection or busy 15, unreachable or none 10
  notes        +10 if they show a comparison with other institutes or a coming intake
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any

from app.models import Lead, LeadContactCheck
from app.services import lead_rules as R
from app.services.crm_analysis import HistorySummary


def recency_points(enquiry: date | None, today: date) -> tuple[int, str]:
    if enquiry is None:
        return R.RECENCY_UNKNOWN_POINTS, "enquiry date unknown"
    days = max((today - enquiry).days, 0)
    for limit, points in R.RECENCY_POINTS:
        if days <= limit:
            return points, f"{days} days ago"
    return R.RECENCY_OLD_POINTS, f"{days} days ago"


def source_group(source: str | None, campaign: str | None = None) -> str | None:
    text = f"{source or ''} {campaign or ''}".lower()
    for group in ("high", "bulk", "ads"):  # bulk before ads: "shiksha campaign" is bulk
        for word in R.SOURCE_GROUPS[group]:
            if re.search(rf"(?<![a-z]){re.escape(word)}(?![a-z])", text):
                return group
    return None


def first_channel(check: LeadContactCheck | None, skip_calls: bool) -> str | None:
    if check is None:
        return None
    if check.phone_valid and check.phone_line_type in ("mobile", "unknown"):
        return "whatsapp"
    if check.email_valid:
        return "email"
    if check.phone_valid and not skip_calls:
        return "voice"  # landline: calls only
    return None


def age_band(enquiry: date | None, today: date) -> str:
    if enquiry is None:
        return "age unknown"
    days = (today - enquiry).days
    return "0-3 months" if days <= 90 else "3-12 months" if days <= 365 else "12+ months"


def opening(history: HistorySummary, enquiry_band: str) -> str:
    signals = history.signals
    if signals.comparing_institutes:
        return "send a comparison with the institutes they named"
    if signals.fee_concern or history.latest_code == "fees_too_high":
        return "open with EMI or scholarship"
    if signals.validity_concern:
        return "cover UGC approval / validity"
    if history.group == "callback":
        return "mention the earlier conversation"
    if enquiry_band == "12+ months":
        return "fresh introduction plus scholarship hook"
    return "reminder of the enquiry plus next batch date"


def _course_label(lead: Lead, course: dict[str, Any] | None) -> str:
    if course and course.get("programme_code"):
        return course["programme_code"]
    return lead.course_enquired or "course unknown"


def compute(
    lead: Lead,
    history: HistorySummary,
    check: LeadContactCheck | None,
    today: date,
    course: dict[str, Any] | None = None,
) -> tuple[int, dict[str, Any]]:
    rec_points, rec_detail = recency_points(lead.enquiry_date, today)
    group = source_group(lead.lead_source, lead.source_campaign)
    src_points = R.SOURCE_POINTS[group] if group else R.SOURCE_UNKNOWN_POINTS
    disp_points = R.DISPOSITION_POINTS.get(history.group, R.DISPOSITION_POINTS["none"])
    signals = history.signals
    bonus_reasons = []
    if signals.comparing_institutes:
        bonus_reasons.append("comparing: " + ", ".join(signals.comparing_institutes))
    if signals.near_intake:
        bonus_reasons.append("wants the coming intake")
    bonus = R.NOTE_BONUS_POINTS if bonus_reasons else 0
    total = min(rec_points + src_points + disp_points + bonus, 100)
    band = age_band(lead.enquiry_date, today)
    channel = first_channel(check, history.skip_calls)
    breakdown = {
        "total": total,
        "recency": {"points": rec_points, "detail": rec_detail},
        "source": {"points": src_points, "group": group or "unknown", "detail": lead.lead_source},
        "disposition": {
            "points": disp_points,
            "group": history.group,
            "latest": history.latest_code,
        },
        "notes": {"points": bonus, "detail": bonus_reasons},
        "segment": " · ".join([_course_label(lead, course), band, group or "unknown"]),
        "first_channel": channel,
        "skip_calls": history.skip_calls,
        "opening": opening(history, band),
        "contact_after": signals.contact_after.isoformat() if signals.contact_after else None,
        "computed_on": today.isoformat(),
    }
    if course is not None:
        breakdown["course_match"] = course
    return total, breakdown
