"""What past CRM dispositions and counsellor notes tell us (Step 13).

    normalise_disposition("RNR x3")       -> ("no_answer", 3)
    rule_signals("Father decides, budget below 1L", today)
        -> {"decision_maker": "parents", "budget_inr": 100000, "fee_concern": True, ...}

Rules handle the common phrases for free. Notes the rules cannot read are sent to the AI
gateway (see crm_analysis.py), which returns the same fields (NoteSignals).
"""

from __future__ import annotations

import re
from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

from app.services import lead_rules as R

# ---------------------------------------------------------------------------
# Dispositions
# ---------------------------------------------------------------------------
_COUNT = re.compile(r"(?:[x×]\s*(\d{1,2})\b|\b(\d{1,2})\s*(?:x|×|times|attempts?|calls?)\b)")


def _has_phrase(text: str, phrase: str) -> bool:
    return re.search(rf"(?<![a-z]){re.escape(phrase)}(?![a-z])", text) is not None


def normalise_disposition(raw: str | None) -> tuple[str, int]:
    """(code, count). Unknown text -> ("unknown", 1). Count reads 'x3', '2 attempts', '3 times'."""
    text = " ".join((raw or "").lower().replace("_", " ").split())
    if not text:
        return "unknown", 0
    count = 1
    m = _COUNT.search(text)
    if m:
        count = int(m[1] or m[2])
    for code, phrases in R.DISPOSITION_PHRASES:
        if any(_has_phrase(text, p) for p in phrases):
            return code, count
    return "unknown", count


# ---------------------------------------------------------------------------
# Signals from notes
# ---------------------------------------------------------------------------
class NoteSignals(BaseModel):
    """Everything is optional: only what the note really says is filled in."""

    decision_maker: Literal["self", "self_with_family", "parents", "employer"] | None = Field(
        default=None, description="Who decides about enrolling"
    )
    budget_inr: int | None = Field(default=None, ge=0, description="Budget in rupees, if stated")
    fee_concern: bool = Field(default=False, description="Worried about fees / cost")
    contact_after: date | None = Field(default=None, description="Asked to be contacted after")
    preferred_contact_time: str | None = Field(default=None, description="e.g. weekend, after 7 pm")
    comparing_institutes: list[str] = Field(default_factory=list, description="Other institutes")
    near_intake: bool = Field(default=False, description="Wants the coming batch / intake")
    career_goal: str | None = Field(default=None, description="e.g. government job, promotion")
    validity_concern: bool = Field(default=False, description="Asked if the degree is valid / UGC")
    opt_out: bool = Field(default=False, description="Asked not to be contacted again")
    confidence: float = Field(default=0.5, ge=0, le=1, description="How sure the reading is")

    def found_anything(self) -> bool:
        return bool(
            self.decision_maker
            or self.budget_inr is not None
            or self.fee_concern
            or self.contact_after
            or self.preferred_contact_time
            or self.comparing_institutes
            or self.near_intake
            or self.career_goal
            or self.validity_concern
            or self.opt_out
        )


_PARENTS = re.compile(
    r"\b(father|mother|papa|mummy|dad|mom|parents?|family|husband|wife|brother|uncle)\b"
    r"[^.;,]{0,25}\b(decide|decides|deciding|decision|will decide|to decide|approval|permission)"
    r"|\b(parents?|father|papa)\s+(decide|decides|will decide)"
)
_EMPLOYER = re.compile(
    r"\b(company|employer|office|manager|hr)\b[^.;,]{0,25}\b(sponsor|approval|approve|pay|reimburse)"
)
_SELF = re.compile(
    r"\b(decides? (him|her)self|own decision|self decision|decide (myself|himself))\b"
)
_BUDGET = re.compile(
    r"budget[^0-9₹.;]{0,25}(?:rs\.?|₹|inr)?\s*([\d][\d,.]*)\s*(lakhs?|lacs?|lac|l|k|thousand)?\b"
)
_AMOUNT_ONLY = re.compile(r"(?:rs\.?|₹|inr)\s*([\d][\d,.]*)\s*(lakhs?|lacs?|lac|l|k)?\b")
_FEE = re.compile(r"\b(fee|fees|expensive|costly|cost|budget|afford|emi|loan)\b")
_COMPARING = re.compile(
    r"\b(?:comparing|compare|compared|considering|also looking at|checking)\s+(?:with\s+)?"
    r"([a-z][a-z &.,-]{2,60})"
)
_NEAR_INTAKE = re.compile(
    r"\b(this|next|coming|upcoming|january|jan|july|jul) (batch|intake|session)\b"
    r"|\bjoin (soon|immediately|asap)\b"
)
_GOVT = re.compile(r"\b(govt|government|sarkari)\s+job\b")
_VALIDITY = re.compile(r"\b(valid|validity|ugc|recogni[sz]ed|approved|aicte|deb)\b")
_OPT_OUT = re.compile(
    r"\b(don'?t|do not|dont|never)\s+(call|contact|disturb|message)\b|\bstop (calling|messaging)\b"
    r"|\bnot interested\b"
)
_WEEKEND = re.compile(r"\b(weekend|saturday|sunday)\b")
_TIME = re.compile(r"\b(after|before|around)\s+(\d{1,2})\s*(am|pm)\b|\b(morning|evening|night)\b")
_AFTER_DATE = re.compile(
    r"\b(?:after|from|post)\s+(\d{1,2})(?:st|nd|rd|th)?\s+([a-z]{3})[a-z]*\b"
    r"|\b(?:after|from|post)\s+([a-z]{3})[a-z]*\s+(\d{1,2})\b"
)
_AFTER_FESTIVAL = re.compile(r"\b(?:after|post)\s+(diwali|holi|dussehra|dasara)\b")
_FESTIVALS = {  # approximate dates; good enough for "contact after"
    "diwali": [date(2025, 10, 20), date(2026, 11, 8), date(2027, 10, 29), date(2028, 10, 17)],
    "holi": [date(2026, 3, 4), date(2027, 3, 22), date(2028, 3, 11)],
    "dussehra": [date(2025, 10, 2), date(2026, 10, 20), date(2027, 10, 9), date(2028, 9, 27)],
}
_FESTIVALS["dasara"] = _FESTIVALS["dussehra"]
_MONTHS = {
    m: i
    for i, m in enumerate(
        ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"],
        start=1,
    )
}
_STOP_WORDS = {"and", "or", "with", "the", "other", "others", "also", "options", "colleges"}


def _amount(number: str, unit: str | None) -> int | None:
    try:
        value = float(number.replace(",", ""))
    except ValueError:
        return None
    unit = (unit or "").lower()
    if unit.startswith(("l", "lac", "lakh")):
        value *= 100_000
    elif unit in ("k", "thousand"):
        value *= 1_000
    elif value < 100:  # "budget below 1.5" almost always means lakh
        value *= 100_000
    return int(value)


def _next_date(day: int, month: int, today: date) -> date | None:
    """This day/month in today's year, or next year if that is more than 6 months ago."""
    try:
        candidate = date(today.year, month, day)
    except ValueError:
        return None
    if (today - candidate).days > 180:
        candidate = date(today.year + 1, month, day)
    return candidate


def _institutes(text: str) -> list[str]:
    names = re.split(r",| and | & | or |/", text)
    found = []
    for name in names:
        clean = " ".join(w for w in name.strip(" .-").split() if w not in _STOP_WORDS)
        if 2 <= len(clean) <= 40 and clean not in ("other", "others"):
            found.append(clean.upper() if len(clean) <= 6 else clean.title())
    return found[:5]


def rule_signals(note: str | None, today: date) -> NoteSignals:
    """Signals found by simple rules. confidence 0.7: pre-filled answers are always confirmed."""
    text = " ".join((note or "").lower().split())
    signals = NoteSignals(confidence=0.7)
    if not text:
        return signals
    if _PARENTS.search(text):
        signals.decision_maker = "parents"
    elif _EMPLOYER.search(text):
        signals.decision_maker = "employer"
    elif _SELF.search(text):
        signals.decision_maker = "self"

    m = _BUDGET.search(text) or (_AMOUNT_ONLY.search(text) if _FEE.search(text) else None)
    if m:
        signals.budget_inr = _amount(m[1], m[2])
    signals.fee_concern = bool(_FEE.search(text))

    festival = _AFTER_FESTIVAL.search(text)
    if festival:
        upcoming = [d for d in _FESTIVALS[festival[1]] if (d - today).days > -30]
        signals.contact_after = upcoming[0] if upcoming else None
    else:
        m = _AFTER_DATE.search(text)
        if m:
            day, month = (m[1], m[2]) if m[1] else (m[4], m[3])
            if month in _MONTHS:
                signals.contact_after = _next_date(int(day), _MONTHS[month], today)

    if _WEEKEND.search(text):
        signals.preferred_contact_time = "weekend"
    else:
        m = _TIME.search(text)
        if m:
            signals.preferred_contact_time = m[0]

    m = _COMPARING.search(text)
    if m:
        signals.comparing_institutes = _institutes(re.split(r"[.;]| call | after ", m[1])[0])
    signals.near_intake = bool(_NEAR_INTAKE.search(text))
    if _GOVT.search(text):
        signals.career_goal = "government job"
    elif "promotion" in text:
        signals.career_goal = "promotion"
    signals.validity_concern = bool(_VALIDITY.search(text))
    signals.opt_out = bool(_OPT_OUT.search(text))
    return signals
