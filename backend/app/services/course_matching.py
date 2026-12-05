"""Course matching (Step 14): free-text course from the CRM -> one programme, or none.

Three passes, cheapest first; every result records how it was found and how sure it is:
  1. alias   - the text equals, or contains, a programme's alias, name or code
  2. similar - PostgreSQL pg_trgm text similarity against aliases and names
  3. ai      - the AI gateway picks from the programme list (only for what is left)
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass

from pydantic import BaseModel, Field
from sqlalchemy import func, literal, select
from sqlalchemy.orm import Session

from app.ai.errors import AIError
from app.ai.prompts import load_prompt
from app.models import Programme
from app.services import lead_rules as R

logger = logging.getLogger("app.course_matching")
_WORDS = re.compile(r"[^a-z0-9]+")
ABBREVIATIONS = {
    "mktg": "marketing",
    "mgmt": "management",
    "fin": "finance",
    "ops": "operations",
    "pg dip": "pgdm",
    "b b a": "bba",
    "m b a": "mba",
    "onl": "online",
}


def normalise_course(text: str | None) -> str:
    value = " " + _WORDS.sub(" ", (text or "").lower()) + " "
    for short, long in ABBREVIATIONS.items():
        value = value.replace(f" {short} ", f" {long} ")
    return " ".join(value.split())


@dataclass
class CourseMatch:
    text: str
    programme_code: str | None
    method: str  # alias | similar | ai | none
    confidence: float

    def as_dict(self) -> dict:
        return {
            "text": self.text,
            "programme_code": self.programme_code,
            "method": self.method,
            "confidence": round(self.confidence, 2),
        }


class _AiChoice(BaseModel):
    programme_code: str | None = Field(default=None, description="One code from the list, or empty")
    confidence: float = Field(default=0, ge=0, le=1)


class CourseMatcher:
    """Matches course texts for one run; caches results so equal texts are matched once."""

    def __init__(self, session: Session, gateway=None, ai_limit: int = R.MAX_AI_NOTES_PER_RUN):
        self.session = session
        self.gateway = gateway
        self.ai_remaining = ai_limit
        self.cache: dict[str, CourseMatch] = {}
        self.programmes = list(
            session.execute(
                select(Programme.code, Programme.name, Programme.aliases)
                .where(Programme.is_active.is_(True))
                .order_by(Programme.code)
            )
        )
        self.names: list[tuple[str, str]] = []  # (normalised name/alias, code), longest first
        for code, name, aliases in self.programmes:
            for value in (code, name, *aliases):
                key = normalise_course(value)
                if key:
                    self.names.append((key, code))
        self.names.sort(key=lambda item: -len(item[0]))

    def match(self, text: str | None) -> CourseMatch:
        key = normalise_course(text)
        if not key:
            return CourseMatch(text or "", None, "none", 0)
        if key not in self.cache:
            self.cache[key] = (
                self._alias(text, key)
                or self._similar(text, key)
                or self._ai(text)
                or CourseMatch(text, None, "none", 0)
            )
        return self.cache[key]

    def _alias(self, text: str, key: str) -> CourseMatch | None:
        for name, code in self.names:
            if key == name:
                return CourseMatch(text, code, "alias", 1.0)
        padded = f" {key} "
        for name, code in self.names:  # longest alias inside the text: "online mba in hr"
            if len(name) >= 3 and f" {name} " in padded:
                return CourseMatch(text, code, "alias", 0.9)
        return None

    def _similar(self, text: str, key: str) -> CourseMatch | None:
        if not self.programmes:
            return None
        names = (
            select(
                Programme.code.label("code"),
                func.unnest(func.array_append(Programme.aliases, func.lower(Programme.name))).label(
                    "name"
                ),
            )
            .where(Programme.is_active.is_(True))
            .subquery()
        )
        score = func.similarity(names.c.name, literal(key))
        row = self.session.execute(
            select(names.c.code, func.max(score).label("score"))
            .group_by(names.c.code)
            .order_by(func.max(score).desc())
            .limit(1)
        ).first()
        if row and row.score is not None and row.score >= R.COURSE_MATCH_SIMILARITY:
            return CourseMatch(text, row.code, "similar", float(row.score))
        return None

    def _ai(self, text: str) -> CourseMatch | None:
        if self.gateway is None or self.ai_remaining <= 0 or not self.programmes:
            return None
        self.ai_remaining -= 1
        prompt = load_prompt("course_match")
        listing = "\n".join(
            f"{code}: {name}" + (f" - {', '.join(aliases)}" if aliases else "")
            for code, name, aliases in self.programmes
        )
        try:
            result = self.gateway.generate_structured(
                _AiChoice,
                prompt.render(course=text[:200], programmes=listing),
                max_tokens=100,
                purpose="course_match",
                prompt_ref=prompt.ref,
            )
        except AIError as error:
            logger.warning("AI course match failed: %s", error.kind)
            return None
        codes = {code for code, _, _ in self.programmes}
        choice = (result.data.programme_code or "").strip().upper()
        if choice in codes and result.data.confidence >= R.AI_MATCH_MIN_CONFIDENCE:
            return CourseMatch(text, choice, "ai", result.data.confidence)
        return None
