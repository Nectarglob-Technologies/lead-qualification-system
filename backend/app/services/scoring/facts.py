"""The facts the engagement and override rules read (Step 20), from plain data.

    reply_minutes            median minutes from an agent message to the student's next reply
    student_questions        student messages that asked something (question / objection intent,
                             or answered from the knowledge base)
    avg_reply_words          average words of the student's typed messages (button taps excluded)
    call_seconds             None until calls exist
    days_since_last_inbound  days since the student last wrote
    days_since_two_way       days since the last two-way exchange
    sentiment                of the latest analysis; "opt_out" when the lead opted out
    unresolved_objection     the latest analysis has an objection still open
    eligible                 the lead's programme: eligible or needs review = true,
                             not eligible = false, not checked = unknown (None)
    not_interested           the lead was closed as not interested / enrolled elsewhere
    email_clicks_7d          clicks on links in our emails in the last 7 days (link checkers
                             and clicks in the first minute are not counted); None = no email
    <data point code>        the option code of each current answer (fee_fit, start_intake...)

None means "not known": a rule reading it does not fire.
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

QUESTION_INTENTS = ("question", "objection")
NOT_INTERESTED = ("not_interested", "enrolled_elsewhere")
OPTED_OUT = "opted_out"


@dataclass(frozen=True)
class Msg:
    sender: str  # student | agent | counsellor | system
    at: datetime
    content: str = ""
    typed: bool = True  # False for a button tap
    understood: dict[str, Any] = field(default_factory=dict)


def _days(now: datetime, then: datetime | None) -> int | None:
    if then is None:
        return None
    return max(0, (now - then).days)


def reply_minutes(messages: list[Msg]) -> float | None:
    waits = []
    asked_at = None
    for m in messages:
        if m.sender == "student":
            if asked_at is not None:
                waits.append(max(0.0, (m.at - asked_at).total_seconds() / 60))
            asked_at = None
        elif m.sender in ("agent", "counsellor"):
            asked_at = m.at
    return round(statistics.median(waits), 1) if waits else None


def asked_something(m: Msg) -> bool:
    u = m.understood or {}
    return bool(u.get("intent") in QUESTION_INTENTS or u.get("objection") or u.get("knowledge"))


def compute(
    messages: list[Msg],
    *,
    now: datetime,
    last_inbound_at: datetime | None = None,
    last_two_way_at: datetime | None = None,
    sentiment: str | None = None,
    objections: list[dict] | None = None,
    close_reason: str | None = None,
    eligibility: str | None = None,
    answers: dict[str, str] | None = None,
    email_clicks_7d: int | None = None,
) -> dict[str, Any]:
    student = [m for m in messages if m.sender == "student"]
    typed = [len(m.content.split()) for m in student if m.typed and m.content.strip()]
    facts: dict[str, Any] = {
        "reply_minutes": reply_minutes(messages),
        "student_questions": sum(1 for m in student if asked_something(m)) if student else None,
        "avg_reply_words": round(sum(typed) / len(typed), 1) if typed else None,
        "call_seconds": None,
        "days_since_last_inbound": _days(now, last_inbound_at),
        "days_since_two_way": _days(now, last_two_way_at),
        "sentiment": "opt_out" if close_reason == OPTED_OUT else sentiment,
        "unresolved_objection": (
            None if objections is None else any(not o.get("resolved") for o in objections)
        ),
        "eligible": {"eligible": True, "needs_review": True, "not_eligible": False}.get(
            eligibility or ""
        ),
        "not_interested": close_reason in NOT_INTERESTED,
        "email_clicks_7d": email_clicks_7d,
    }
    for code, option in (answers or {}).items():
        if code not in facts and option:
            facts[code] = option
    return facts
