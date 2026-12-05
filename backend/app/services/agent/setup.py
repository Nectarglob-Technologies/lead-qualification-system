"""The questions setup for one lead's programme, and what we already know, as plain data.

conversation_service builds these from the database (Step 8 setup with the programme's
differences applied); tests build them by hand.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

# Answer sources whose answers are confirmed with the student instead of being trusted
UNCONFIRMED_SOURCES = frozenset({"crm_note", "crm_import"})

DIM_ELIGIBILITY = "eligibility"
DIM_PROFILE = "profile"

# Asked last, after the qualification questions
DP_NEXT_STEP = "next_step_request"
DP_CONTACT_TIME = "preferred_contact_time"
DP_COURSE_CLARITY = "course_clarity"
DP_SPECIALISATION = "specialisation"
NEXT_STEP_CALLBACK = "callback_or_application"
WRAP_UP = (DP_NEXT_STEP, DP_CONTACT_TIME)

# Option codes recorded when a question was asked too often without an answer
FALLBACK_OPTIONS = ("not_answered", "unknown")


@dataclass(frozen=True)
class OptionInfo:
    code: str
    label: str


@dataclass(frozen=True)
class QuestionText:
    text: str
    quick_replies: tuple[str, ...] = ()


@dataclass(frozen=True)
class PointInfo:
    code: str
    label: str
    dimension: str
    value_type: str  # choice | number | text | date | boolean
    required: bool = False
    sort_order: int = 100
    options: tuple[OptionInfo, ...] = ()
    questions: dict[str, QuestionText] = field(default_factory=dict)  # language -> text
    hint: str | None = None

    def option(self, code: str | None) -> OptionInfo | None:
        return next((o for o in self.options if o.code == code), None)

    def question(self, language: str) -> QuestionText | None:
        return self.questions.get(language) or self.questions.get("en")

    @property
    def askable(self) -> bool:
        return bool(self.questions)


@dataclass
class Setup:
    """Active, not-excluded data points for the lead's programme, in sort order."""

    programme_code: str | None
    programme_name: str | None
    points: dict[str, PointInfo] = field(default_factory=dict)
    course_words: tuple[str, ...] = ()  # programme names and aliases, lower case
    specialisations: tuple[str, ...] = ()  # specialisation names, lower case

    def ordered(self) -> list[PointInfo]:
        return sorted(self.points.values(), key=lambda p: (p.sort_order, p.code))


@dataclass
class Known:
    """The current answer for one data point."""

    option_code: str | None = None
    number: Decimal | float | None = None
    text: str | None = None
    source: str = "conversation"

    @property
    def confirmed(self) -> bool:
        return self.source not in UNCONFIRMED_SOURCES


@dataclass
class Found:
    """An answer read from a student message (to be saved)."""

    code: str
    option_code: str | None = None
    number: float | None = None
    text: str | None = None
    confidence: float = 0.9
    how: str = "rules"  # quick_reply | rules | ai | confirmed | skipped

    def as_known(self) -> Known:
        return Known(self.option_code, self.number, self.text, "conversation")

    def as_dict(self) -> dict:
        return {
            "data_point": self.code,
            "option": self.option_code,
            "number": self.number,
            "text": self.text,
            "confidence": round(self.confidence, 2),
            "how": self.how,
        }
