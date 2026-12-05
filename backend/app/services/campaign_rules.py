"""Campaign rules without a database (Step 22): the segment's keys, the control-group split
and the timing of steps in India time. Used by campaign_service; tested on their own."""

from __future__ import annotations

import hashlib
import re
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
# Lead statuses (app.models.enums.LeadStatus values; plain text so this module needs no models)
ALL_STATUSES = (
    "new", "excluded", "ready", "in_outreach", "engaged", "qualified", "nurture",
    "unresponsive", "with_counsellor", "enrolled", "closed",
)  # fmt: skip
NEVER_ENROL = ("excluded", "closed", "enrolled", "with_counsellor")
DEFAULT_STATUSES = ("ready", "new", "nurture")
CHANNELS_READY = ("whatsapp", "email")
SEGMENT_KEYS = {
    "programme_code": 'programme codes, e.g. ["NVU-OMBA"]',
    "course_enquired": 'words in the enquired course, e.g. ["mba"]',
    "lead_source": 'words in the lead source, e.g. ["facebook"]',
    "status": "lead statuses (default: ready, new, nurture)",
    "min_priority": "lowest outreach priority, e.g. 40",
    "tier": 'lead tiers, e.g. ["warm", "nurture"]',
    "preferred_language": 'languages, e.g. ["en", "hi"]',
    "city": "cities",
    "enquired_within_days": "only enquiries of the last N days",
    "first_channel": "the suggested first channel: whatsapp or email",
}


def as_list(value: Any) -> list[str]:
    if value is None:
        return []
    items = value if isinstance(value, list | tuple) else [value]
    return [str(item).strip() for item in items if str(item).strip()]


def segment_problems(segment: dict[str, Any]) -> list[str]:
    problems = []
    unknown = set(segment) - set(SEGMENT_KEYS)
    if unknown:
        problems.append(
            "unknown segment keys: " + ", ".join(sorted(unknown))
            + " (known: " + ", ".join(sorted(SEGMENT_KEYS)) + ")"
        )  # fmt: skip
    for key in ("min_priority", "enquired_within_days"):
        if key in segment:
            try:
                if int(segment[key]) < 0:
                    raise ValueError
            except (TypeError, ValueError):
                problems.append(f"{key} must be a whole number of 0 or more")
    for status in as_list(segment.get("status")):
        if status not in ALL_STATUSES or status in NEVER_ENROL:
            problems.append(f"status '{status}' can't be used in a campaign")
    for channel in as_list(segment.get("first_channel")):
        if channel not in CHANNELS_READY:
            problems.append("first_channel must be whatsapp or email")
    return problems


def in_control_group(campaign_id: int, lead_id: uuid.UUID, pct) -> bool:
    """Stable: the same lead always falls on the same side for this campaign."""
    if not pct:
        return False
    digest = hashlib.sha256(f"{campaign_id}:{lead_id}".encode()).digest()
    return int.from_bytes(digest[:4], "big") % 10000 < float(pct) * 100


# ---------------------------------------------------------------------------------------
# Timing (India time)
# ---------------------------------------------------------------------------------------
def step_time(enrolled_at: datetime, step, *, now: datetime) -> datetime:
    """When a step is due: enrolment day + day_offset, inside the step's hours, not before
    now. Outside the hours it moves to the next window start."""
    day = enrolled_at.astimezone(IST).date() + timedelta(days=step.day_offset)
    start = datetime.combine(day, step.window_start, IST)
    return next_window(max(start, now.astimezone(IST)), step)


def next_window(moment: datetime, step) -> datetime:
    local = moment.astimezone(IST)
    opens = datetime.combine(local.date(), step.window_start, IST)
    closes = datetime.combine(local.date(), step.window_end, IST)
    if local < opens:
        return opens.astimezone(UTC)
    if local >= closes:
        return datetime.combine(
            local.date() + timedelta(days=1), step.window_start, IST
        ).astimezone(UTC)
    return local.astimezone(UTC)


def in_window(moment: datetime, step) -> bool:
    local = moment.astimezone(IST).time()
    return step.window_start <= local < step.window_end


# Variables supported by the live WhatsApp and email renderers.
FILLABLE = {
    "whatsapp": ("first_name", "programme"),
    "email": ("first_name", "programme", "chat_link"),
}
_PLACEHOLDER = re.compile(r"{{\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*}}")


def placeholder_problems(
    channel: str, subject: str | None, body: str | None, variables=()
) -> list[str]:
    """Return template variables that the sender cannot fill."""
    allowed = FILLABLE.get(channel)
    if allowed is None:
        return []
    found = set(_PLACEHOLDER.findall(f"{subject or ''} {body or ''}")) | set(variables or ())
    return sorted(found - set(allowed))
