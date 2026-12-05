"""Which question comes next.

Order:
  1. eligibility: the highest qualification first, then what the eligibility check says is
     missing for this programme (e.g. graduation %), and CRM-note answers it relies on
  2. required questions (Step 8 setup, with this programme's differences), in sort order
  3. optional questions, in sort order (profile details such as specialisation are not asked)
  4. wrap-up: the next step ("Shall a counsellor call you?"), then the preferred call time if
     the student wants a call

Skipped: answers the student or a counsellor already gave, questions excluded for this
programme, data points without a question text, and questions asked too often without an
answer. Answers from CRM notes or imports are confirmed ("Our notes say ... — is that right?")
instead of being asked from scratch.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.services.agent.setup import (
    DIM_ELIGIBILITY,
    DIM_PROFILE,
    DP_CONTACT_TIME,
    DP_NEXT_STEP,
    NEXT_STEP_CALLBACK,
    WRAP_UP,
    Known,
    PointInfo,
    Setup,
)
from app.services.agent.state import AgentState
from app.services.agent.understand import DP_QUALIFICATION

ASK = "ask"
CONFIRM = "confirm"


@dataclass(frozen=True)
class Ask:
    code: str
    mode: str = ASK  # ask | confirm


@dataclass
class EligView:
    """What the eligibility check said (kept in the state between messages)."""

    outcome: str  # eligible | rerouted | needs_review | incomplete | not_eligible | no_programme
    missing: list[str] = field(default_factory=list)  # data points to ask
    relevant: list[str] = field(default_factory=list)  # data points the rules use
    route_to: str | None = None  # programme to offer instead
    route_name: str | None = None
    summary: str = ""  # e.g. "Graduation 45% is below the 50% minimum"
    programme_code: str | None = None  # the programme that was checked

    def to_dict(self) -> dict[str, Any]:
        return {
            "outcome": self.outcome,
            "missing": list(self.missing),
            "relevant": list(self.relevant),
            "route_to": self.route_to,
            "route_name": self.route_name,
            "summary": self.summary,
            "programme_code": self.programme_code,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> EligView | None:
        if not data or not data.get("outcome"):
            return None
        return cls(
            outcome=data["outcome"],
            missing=list(data.get("missing") or []),
            relevant=list(data.get("relevant") or []),
            route_to=data.get("route_to"),
            route_name=data.get("route_name"),
            summary=data.get("summary") or "",
            programme_code=data.get("programme_code"),
        )


def _usable(point: PointInfo | None, state: AgentState) -> bool:
    return point is not None and point.askable and point.code not in state.skipped


def _ask_or_confirm(code: str, known: dict[str, Known]) -> Ask | None:
    answer = known.get(code)
    if answer is None:
        return Ask(code, ASK)
    if not answer.confirmed:
        return Ask(code, CONFIRM)
    return None


def _eligibility_codes(setup: Setup, state: AgentState) -> list[str]:
    view = EligView.from_dict(state.eligibility)
    codes = [DP_QUALIFICATION] if DP_QUALIFICATION in setup.points else []
    if view:
        codes += view.missing + view.relevant
    seen: list[str] = []
    for code in codes:
        if code not in seen:
            seen.append(code)
    return seen


def plan(setup: Setup, known: dict[str, Known], state: AgentState) -> Ask | None:
    view = EligView.from_dict(state.eligibility)
    missing = set(view.missing) if view else set()
    for code in _eligibility_codes(setup, state):
        if not _usable(setup.points.get(code), state):
            continue
        answer = known.get(code)
        if answer is None and (code == DP_QUALIFICATION or code in missing):
            return Ask(code, ASK)
        if answer is not None and not answer.confirmed:
            return Ask(code, CONFIRM)

    for required in (True, False):
        for point in setup.ordered():
            if point.required != required or point.code in WRAP_UP:
                continue
            if point.dimension == DIM_ELIGIBILITY:
                continue  # asked above, only when the rules need them
            if point.dimension == DIM_PROFILE and not point.required:
                continue
            if not _usable(point, state):
                continue
            step = _ask_or_confirm(point.code, known)
            if step:
                return step

    if _usable(setup.points.get(DP_NEXT_STEP), state):
        step = _ask_or_confirm(DP_NEXT_STEP, known)
        if step:
            return step
    wants_call = (
        known.get(DP_NEXT_STEP) is not None
        and known[DP_NEXT_STEP].option_code == NEXT_STEP_CALLBACK
    ) or state.handover is not None
    if wants_call and _usable(setup.points.get(DP_CONTACT_TIME), state):
        return _ask_or_confirm(DP_CONTACT_TIME, known)
    return None


def required_open(setup: Setup, known: dict[str, Known]) -> list[str]:
    """Required questions (other than eligibility) still without a confirmed answer.
    Data points the agent cannot ask (no question text) are not counted."""
    result = []
    for point in setup.ordered():
        if not point.required or point.dimension == DIM_ELIGIBILITY or not point.askable:
            continue
        answer = known.get(point.code)
        if answer is None or not answer.confirmed:
            result.append(point.code)
    return result
