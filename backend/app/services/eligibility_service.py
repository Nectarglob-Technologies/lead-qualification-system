"""Eligibility for leads (Step 16): read answers and rules, run the engine, keep the results.

- Results go to lq.eligibility_result as history: the newest row per lead and programme is
  the current one. "incomplete" is never stored (the agent asks the missing question).
- A counsellor's decision (checked_by = counsellor) stays the current one: later automatic
  checks do not replace it.
- The same result twice in a row is not stored again.
- Re-routing is only suggested (route_to); the lead's programme is not changed here: the
  agent confirms it with the student (Step 17).
Services flush, routes commit. Every saved change writes an audit row.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session, selectinload

from app.core.errors import BadRequestError, NotFoundError
from app.models import (
    AnswerOption,
    DataPoint,
    EligibilityResult,
    Lead,
    Programme,
    QualificationAnswer,
)
from app.models.enums import AnswerSource, EligibilityCheckedBy
from app.services import eligibility as E
from app.services.changes import audit

ENTITY = "eligibility"
UNCONFIRMED_SOURCES = {AnswerSource.CRM_NOTE, AnswerSource.CRM_IMPORT}
_FINAL_YEAR = re.compile(r"\b(final|last)\s+year\b|\bpursuing\b|\bappearing\b|\bstudying\b", re.I)
_NUMBER = re.compile(r"\d+(?:\.\d+)?")


@dataclass
class ProgrammeDecision:
    programme: E.ProgrammeInfo
    decision: E.Decision
    counsellor_decision: EligibilityResult | None = None  # kept instead of the engine's result


@dataclass
class LeadCheck:
    lead_id: uuid.UUID
    profile: E.Profile
    enquired: ProgrammeDecision | None
    alternatives: list[ProgrammeDecision] = field(default_factory=list)
    checked: list[ProgrammeDecision] = field(default_factory=list)  # all programmes, if asked
    saved: int = 0

    @property
    def route_to(self) -> str | None:
        """The programme to talk about: the enquired one if eligible, else the best other one."""
        if self.enquired and self._status(self.enquired) == E.ELIGIBLE:
            return self.enquired.programme.code
        if self.alternatives:
            return self.alternatives[0].programme.code
        return None

    @staticmethod
    def _status(item: ProgrammeDecision) -> str:
        return item.counsellor_decision.status if item.counsellor_decision else item.decision.status

    @property
    def outcome(self) -> str:
        """eligible | rerouted | needs_review | incomplete | not_eligible | no_programme"""
        if self.enquired is None:
            if any(self._status(i) == E.ELIGIBLE for i in self.checked):
                return "eligible"
            if not self.checked:
                return "no_programme"
            statuses = {self._status(i) for i in self.checked}
            for status in (E.NEEDS_REVIEW, E.INCOMPLETE):
                if status in statuses:
                    return status
            return E.NOT_ELIGIBLE
        status = self._status(self.enquired)
        if status == E.ELIGIBLE:
            return "eligible"
        if self.alternatives:
            return "rerouted"
        return status


# ---------------------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------------------
def get_lead(session: Session, lead_id: uuid.UUID) -> Lead:
    lead = session.get(Lead, lead_id)
    if lead is None:
        raise NotFoundError("Lead not found.")
    return lead


def _number(answer: QualificationAnswer) -> float | None:
    if answer.value_number is not None:
        return float(answer.value_number)
    match = _NUMBER.search(answer.value_text or "")
    return float(match.group()) if match else None


def load_profile(session: Session, lead_id: uuid.UUID) -> E.Profile:
    """The student's current eligibility answers (newest first wins)."""
    rows = session.execute(
        select(QualificationAnswer, DataPoint.code, AnswerOption.code)
        .join(DataPoint, DataPoint.id == QualificationAnswer.data_point_id)
        .outerjoin(AnswerOption, AnswerOption.id == QualificationAnswer.answer_option_id)
        .where(
            QualificationAnswer.lead_id == lead_id,
            QualificationAnswer.is_current.is_(True),
            DataPoint.code.in_([E.DP_QUALIFICATION, E.DP_GRADUATION, E.DP_EXPERIENCE, E.DP_AGE]),
        )
        .order_by(QualificationAnswer.captured_at.desc(), QualificationAnswer.id.desc())
    ).all()
    profile = E.Profile()
    seen: set[str] = set()
    for answer, code, option in rows:
        if code in seen:
            continue
        seen.add(code)
        unconfirmed = answer.source in UNCONFIRMED_SOURCES
        if code == E.DP_QUALIFICATION:
            value = (option or answer.value_text or "").strip().lower()
            profile.qualification = value or None
            profile.final_year = bool(_FINAL_YEAR.search(answer.value_text or ""))
            field_name = "qualification"
        elif code == E.DP_GRADUATION:
            profile.graduation_pct = _number(answer)
            field_name = "graduation_pct"
        elif code == E.DP_EXPERIENCE:
            profile.work_experience_years = _number(answer)
            field_name = "work_experience_years"
        else:
            number = _number(answer)
            profile.age = int(number) if number is not None else None
            field_name = "age"
        if unconfirmed:
            profile.unconfirmed.add(field_name)
    return profile


def _programmes(session: Session) -> list[Programme]:
    return list(
        session.scalars(
            select(Programme)
            .where(Programme.is_active.is_(True))
            .options(selectinload(Programme.eligibility_rule))
            .order_by(Programme.code)
        )
    )


def _info(programme: Programme) -> E.ProgrammeInfo:
    return E.ProgrammeInfo(programme.code, programme.name, programme.university, programme.level)


def _rule(programme: Programme) -> E.Rule:
    return E.rule_from(programme.code, programme.eligibility_rule)


def current_results(session: Session, lead_id: uuid.UUID) -> list[EligibilityResult]:
    """The newest result per programme (the current ones)."""
    rows = session.scalars(
        select(EligibilityResult)
        .where(EligibilityResult.lead_id == lead_id)
        .order_by(EligibilityResult.checked_at.desc(), EligibilityResult.id.desc())
    )
    latest: dict[str, EligibilityResult] = {}
    for row in rows:
        latest.setdefault(row.programme_code, row)
    return sorted(latest.values(), key=lambda r: r.programme_code)


# ---------------------------------------------------------------------------------------
# Checking
# ---------------------------------------------------------------------------------------
def _save(session, lead_id, item: ProgrammeDecision, current: dict) -> bool:
    decision = item.decision
    if decision.status not in E.DECISIVE:
        return False
    latest = current.get(decision.programme_code)
    if latest is not None and latest.checked_by == EligibilityCheckedBy.COUNSELLOR:
        item.counsellor_decision = latest  # a person decided: keep it
        return False
    if (
        latest is not None
        and latest.status == decision.status
        and latest.reasons == decision.reasons
    ):
        return False  # nothing changed
    session.add(
        EligibilityResult(
            lead_id=lead_id,
            programme_code=decision.programme_code,
            status=decision.status,
            checked_by=EligibilityCheckedBy.RULES_ENGINE,
            reasons=decision.reasons,
        )
    )
    return True


def check_lead(
    session: Session,
    lead_id: uuid.UUID,
    *,
    programme_code: str | None = None,
    all_programmes: bool = False,
    save: bool = True,
    actor=None,
) -> LeadCheck:
    lead = get_lead(session, lead_id)
    profile = load_profile(session, lead.id)
    programmes = _programmes(session)
    by_code = {p.code: p for p in programmes}
    code = (programme_code or lead.programme_code or "").strip().upper() or None
    if code and code not in by_code:
        if session.get(Programme, code) is None:
            raise NotFoundError(f"Programme {code} not found.")
        raise BadRequestError(f"Programme {code} is not active.")
    current = {r.programme_code: r for r in current_results(session, lead.id)} if save else {}

    result = LeadCheck(lead.id, profile, None)
    candidates = [(_info(p), _rule(p)) for p in programmes]
    if code:
        enquired = by_code[code]
        result.enquired = ProgrammeDecision(_info(enquired), E.evaluate(profile, _rule(enquired)))
        if result.enquired.decision.status == E.NOT_ELIGIBLE:
            result.alternatives = [
                ProgrammeDecision(info, decision)
                for info, decision in E.suggest(profile, _info(enquired), candidates)
            ]
    if not code or all_programmes:
        result.checked = [
            ProgrammeDecision(info, E.evaluate(profile, rule)) for info, rule in candidates
        ]
        if not code:
            result.alternatives = [
                ProgrammeDecision(info, decision)
                for info, decision in E.suggest(profile, None, candidates)
            ]
    if save:
        items = [i for i in (result.enquired, *result.alternatives, *result.checked) if i]
        seen = set()
        for item in items:
            if item.decision.programme_code in seen:
                continue
            seen.add(item.decision.programme_code)
            result.saved += _save(session, lead.id, item, current)
        if result.saved:
            audit(
                session,
                ENTITY,
                lead.id,
                "check",
                actor,
                after={
                    "programme": code,
                    "outcome": result.outcome,
                    "route_to": result.route_to,
                    "saved": result.saved,
                },
            )
        session.flush()
    return result


def review(
    session: Session,
    lead_id: uuid.UUID,
    programme_code: str,
    status: str,
    note: str,
    *,
    actor,
) -> EligibilityResult:
    """A person decides a case (usually a needs_review one). It stays the current result."""
    lead = get_lead(session, lead_id)
    code = programme_code.strip().upper()
    if session.get(Programme, code) is None:
        raise NotFoundError(f"Programme {code} not found.")
    if status not in (E.ELIGIBLE, E.NOT_ELIGIBLE):
        raise BadRequestError("status must be eligible or not_eligible.")
    note = " ".join((note or "").split())
    if len(note) < 3:
        raise BadRequestError("Please give a short reason.")
    row = EligibilityResult(
        lead_id=lead.id,
        programme_code=code,
        status=status,
        checked_by=EligibilityCheckedBy.COUNSELLOR,
        reasons=[
            {
                "rule": "counsellor",
                "outcome": status,
                "required": None,
                "actual": None,
                "note": note[:1000],
                "by": getattr(actor, "full_name", None),
            }
        ],
    )
    session.add(row)
    session.flush()
    audit(
        session,
        ENTITY,
        lead.id,
        "review",
        actor,
        after={"programme": code, "status": status, "note": note[:1000]},
    )
    return row


def what_if(
    session: Session, profile: E.Profile, programme_code: str | None = None
) -> tuple[list[ProgrammeDecision], list[ProgrammeDecision]]:
    """Decisions for typed-in answers. Nothing is saved."""
    programmes = _programmes(session)
    candidates = [(_info(p), _rule(p)) for p in programmes]
    if programme_code:
        code = programme_code.strip().upper()
        match = next((p for p in programmes if p.code == code), None)
        if match is None:
            raise NotFoundError(f"Active programme {code} not found.")
        decision = ProgrammeDecision(_info(match), E.evaluate(profile, _rule(match)))
        others = (
            [ProgrammeDecision(i, d) for i, d in E.suggest(profile, _info(match), candidates)]
            if decision.decision.status == E.NOT_ELIGIBLE
            else []
        )
        return [decision], others
    decisions = [ProgrammeDecision(i, E.evaluate(profile, r)) for i, r in candidates]
    return decisions, [ProgrammeDecision(i, d) for i, d in E.suggest(profile, None, candidates)]


def recheck_programme(session: Session, programme_code: str, *, actor=None) -> dict[str, Any]:
    """After a programme's rules changed: check again every lead with that programme or with a
    result for it. Merged duplicates are skipped. Returns counts."""
    code = programme_code.strip().upper()
    if session.get(Programme, code) is None:
        raise NotFoundError(f"Programme {code} not found.")
    with_result = select(EligibilityResult.lead_id).where(EligibilityResult.programme_code == code)
    lead_ids = list(
        session.scalars(
            select(Lead.id)
            .where(or_(Lead.programme_code == code, Lead.id.in_(with_result)))
            .where(Lead.merged_into_lead_id.is_(None))
            .order_by(Lead.id)
        )
    )
    counts: dict[str, int] = {}
    changed = 0
    for lead_id in lead_ids:
        check = check_lead(session, lead_id, programme_code=code, actor=None)
        status = check.enquired.decision.status if check.enquired else "none"
        if check.enquired and check.enquired.counsellor_decision is not None:
            status = "kept_counsellor_decision"
        counts[status] = counts.get(status, 0) + 1
        changed += check.saved > 0
    audit(
        session,
        ENTITY,
        code,
        "recheck",
        actor,
        after={"programme": code, "leads": len(lead_ids), "changed": changed, "counts": counts},
    )
    session.flush()
    return {"programme": code, "leads": len(lead_ids), "changed": changed, "by_status": counts}
