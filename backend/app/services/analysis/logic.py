"""Response analysis (Step 19): what a counsellor should know after a conversation.

One AI call reads the conversation and returns a summary, the student's sentiment, the
objections (resolved or not), answers the chat missed, a next best action and key facts.
Code checks all of it before anything is saved:

  - summary: short, and no number that is not in the conversation or the answers
  - sentiment: one of four; "opt_out" only if the stop word list fired (never on the AI's
    word alone), and always "opt_out" when it did
  - objections: the seven known types only; the ones the agent already recorded are kept
  - missed answers: a known data point and option, a quote that really appears in a student
    message, only for empty or unconfirmed answers (never eligibility ones: the agent asks
    those itself), confidence capped at 0.85
  - next best action: from a fixed list, and fixed by rules where the outcome is certain
    (stopped, not eligible, not interested)
  - key facts: word-for-word student quotes only

When the AI is off or fails, rules build the same result from what the agent recorded.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, Field

from app.services.agent import objections as O
from app.services.agent.answers import numbers_in
from app.services.agent.planner import EligView
from app.services.agent.replies import known_value
from app.services.agent.setup import (
    DIM_ELIGIBILITY,
    DP_CONTACT_TIME,
    DP_NEXT_STEP,
    Found,
    Known,
    Setup,
)
from app.services.agent.state import AgentState
from app.services.agent.understand import NUMBER_RANGES

POSITIVE, NEUTRAL, NEGATIVE, OPT_OUT = "positive", "neutral", "negative", "opt_out"
SENTIMENTS = (POSITIVE, NEUTRAL, NEGATIVE, OPT_OUT)

NEXT_ACTIONS: dict[str, str] = {
    "call_now": "Call the student now",
    "call_at_preferred_time": "Call at the student's preferred time",
    "send_details": "Send the programme details the student asked for",
    "eligibility_review": "Review eligibility (a counsellor must decide)",
    "nurture_later": "Keep in touch later (nurture)",
    "close_not_eligible": "Close: not eligible for any programme",
    "respect_opt_out": "Do not contact: the student opted out",
    "no_action": "No action needed yet",
}

MAX_SUMMARY = 900
MAX_FACTS = 4
MAX_FACT = 200
MAX_MESSAGES = 60
MAX_MESSAGE_CHARS = 500
AI_MIN_CONFIDENCE = 0.6
AI_MAX_CONFIDENCE = 0.85
PAID = ("full_fee", "emi", "loan")
LATER_STARTS = ("6_to_12_months", "over_12_months")
_SPACE = re.compile(r"\s+")


# ---------------------------------------------------------------------------------------
# Input and result
# ---------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Line:
    message_id: int
    sender: str  # student | agent
    text: str


@dataclass
class AnalysisInput:
    lines: list[Line]
    setup: Setup
    known: dict[str, Known]
    state: AgentState
    name: str | None = None
    stopped: bool = False  # the stop word list fired in this conversation
    objection_events: list[tuple[str, bool]] = field(default_factory=list)  # (kind, repeated)


@dataclass
class AnalysisResult:
    summary: str
    sentiment: str
    objections: list[dict[str, Any]]
    next_best_action: str
    key_facts: list[str] = field(default_factory=list)
    answers: list[tuple[Found, int]] = field(default_factory=list)  # (answer, message id)
    method: str = "rules"  # ai | rules
    dropped: list[str] = field(default_factory=list)  # what the checks removed, and why

    @property
    def next_best_action_label(self) -> str:
        return NEXT_ACTIONS.get(self.next_best_action, self.next_best_action)


# ---------------------------------------------------------------------------------------
# What the AI returns
# ---------------------------------------------------------------------------------------
class AiObjection(BaseModel):
    kind: str = Field(default="", description="fees, time, recognition, online_value, "
                      "placement, family or thinking")  # fmt: skip
    resolved: bool = Field(default=False, description="true when the worry was settled")
    note: str | None = Field(default=None, description="a few words on how")


class AiMissedAnswer(BaseModel):
    data_point: str = ""
    option_code: str | None = None
    number: float | None = None
    text: str | None = None
    quote: str = Field(default="", description="the student's exact words that show it")
    confidence: float = Field(default=0, ge=0, le=1)


class AiConversationAnalysis(BaseModel):
    summary: str = Field(default="", description="3-5 plain sentences for the counsellor")
    sentiment: str = Field(default=NEUTRAL, description="positive, neutral, negative, opt_out")
    objections: list[AiObjection] = Field(default_factory=list)
    answers: list[AiMissedAnswer] = Field(default_factory=list)
    next_best_action: str = Field(default="no_action")
    key_facts: list[str] = Field(default_factory=list, description="exact student quotes")


# ---------------------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------------------
def _flat(text: str | None) -> str:
    return _SPACE.sub(" ", (text or "").strip())


def _norm(text: str | None) -> str:
    return _flat(text).lower().strip(" .,!?\"'")


def student_message_with(lines: list[Line], quote: str) -> int | None:
    """The id of the student message that contains the quote (case and spaces ignored)."""
    wanted = _norm(quote)
    if len(wanted) < 2:
        return None
    for line in lines:
        if line.sender == "student" and wanted in _flat(line.text).lower():
            return line.message_id
    return None


def open_points(data: AnalysisInput) -> list[str]:
    """Data points the analysis may fill: empty or unconfirmed, not eligibility ones."""
    codes = []
    for point in data.setup.ordered():
        if point.dimension == DIM_ELIGIBILITY:
            continue
        answer = data.known.get(point.code)
        if answer is None or not answer.confirmed:
            codes.append(point.code)
    return codes


def allowed_numbers(data: AnalysisInput) -> set[float]:
    numbers: set[float] = set()
    for line in data.lines:
        numbers |= numbers_in(line.text)
    for answer in data.known.values():
        if answer.number is not None:
            numbers.add(float(answer.number))
        numbers |= numbers_in(answer.text or "")
    for point in data.setup.points.values():
        for option in point.options:
            numbers |= numbers_in(option.label)
    numbers |= numbers_in(data.setup.programme_name or "")
    return numbers


# ---------------------------------------------------------------------------------------
# Transcript and prompt
# ---------------------------------------------------------------------------------------
def transcript(lines: list[Line]) -> str:
    shown = lines[-MAX_MESSAGES:]
    rows = []
    if len(lines) > len(shown):
        rows.append(f"(the first {len(lines) - len(shown)} messages are left out)")
    for line in shown:
        who = "Student" if line.sender == "student" else "Assistant"
        rows.append(f"[{line.message_id}] {who}: {_flat(line.text)[:MAX_MESSAGE_CHARS]}")
    return "\n".join(rows)


def known_listing(data: AnalysisInput) -> str:
    rows = []
    for point in data.setup.ordered():
        answer = data.known.get(point.code)
        if answer is None:
            continue
        value = known_value(point, answer)
        flag = "" if answer.confirmed else " (from CRM notes, not confirmed)"
        rows.append(f"- {point.label}: {value}{flag}")
    return "\n".join(rows) or "(none yet)"


def open_listing(data: AnalysisInput) -> str:
    rows = []
    for code in open_points(data):
        point = data.setup.points[code]
        row = f"- {code} ({point.value_type}): {point.label}"
        if point.options:
            row += ". Options: " + ", ".join(f"{o.code} = {o.label}" for o in point.options)
        rows.append(row)
    return "\n".join(rows) or "(none)"


def prompt_values(data: AnalysisInput, today: str) -> dict[str, str]:
    view = EligView.from_dict(data.state.eligibility)
    eligibility = "not checked yet"
    if view:
        eligibility = view.outcome + (f" ({view.summary})" if view.summary else "")
    return {
        "today": today,
        "name": data.name or "the student",
        "programme": data.setup.programme_name or "no programme yet",
        "stage": data.state.stage,
        "eligibility": eligibility,
        "known": known_listing(data),
        "open": open_listing(data),
        "objections": ", ".join(data.state.objections) or "none",
        "questions": "; ".join(data.state.notes) or "none",
        "actions": "\n".join(f"- {code}: {label}" for code, label in NEXT_ACTIONS.items()),
        "transcript": transcript(data.lines),
    }


# ---------------------------------------------------------------------------------------
# Rules (always computed; the fallback, and the floor under the AI)
# ---------------------------------------------------------------------------------------
def rules_objections(data: AnalysisInput) -> list[dict[str, Any]]:
    repeated = {kind for kind, again in data.objection_events if again}
    kinds = list(dict.fromkeys([*data.state.objections, *(k for k, _ in data.objection_events)]))
    fee = data.known.get("fee_fit")
    result = []
    for kind in kinds:
        if kind == O.FEES:
            resolved = fee is not None and fee.option_code in PAID
        else:
            resolved = kind not in repeated
        result.append({"kind": kind, "resolved": resolved, "note": None, "by": "rules"})
    return result


def rules_sentiment(data: AnalysisInput, objections: list[dict[str, Any]]) -> str:
    state = data.state
    if data.stopped:
        return OPT_OUT
    if state.closed_reason in ("not_interested", "enrolled_elsewhere"):
        return NEGATIVE
    handover = (state.handover or {}).get("reason")
    if handover == "repeated_objection" or any(not o["resolved"] for o in objections):
        return NEGATIVE
    if state.qualified or handover in ("asked_for_person", "callback_requested"):
        return POSITIVE
    return NEUTRAL


def rules_action(data: AnalysisInput) -> str:
    state = data.state
    reason = state.closed_reason
    if data.stopped or reason == "opted_out":
        return "respect_opt_out"
    if reason in ("not_eligible", "declined_offer"):
        return "close_not_eligible"
    if reason in ("not_interested", "enrolled_elsewhere", "wrong_number"):
        return "no_action"
    view = EligView.from_dict(state.eligibility)
    if view and view.outcome == "needs_review":
        return "eligibility_review"
    next_step = data.known.get(DP_NEXT_STEP)
    wants_call = state.handover is not None or (
        next_step is not None and next_step.option_code == "callback_or_application"
    )
    if wants_call:
        return "call_at_preferred_time" if DP_CONTACT_TIME in data.known else "call_now"
    if next_step is not None and next_step.option_code == "fees_or_details":
        return "send_details"
    start = data.known.get("start_intake")
    later = start is not None and start.option_code in LATER_STARTS
    if state.stage == "paused" or later:
        return "nurture_later"
    if state.qualified:
        return "call_now"
    return "no_action"


def certain_action(data: AnalysisInput) -> str | None:
    """Outcomes the AI may not change."""
    action = rules_action(data)
    if action in ("respect_opt_out", "close_not_eligible"):
        return action
    if data.state.closed_reason in ("not_interested", "enrolled_elsewhere", "wrong_number"):
        return "no_action"
    return None


def rules_summary(data: AnalysisInput, objections: list[dict[str, Any]]) -> str:
    state = data.state
    name = data.name or "The student"
    programme = data.setup.programme_name or "our programmes"
    sentences = [f"{name} enquired about {programme}."]
    facts = []
    for point in data.setup.ordered():
        answer = data.known.get(point.code)
        if answer is not None and answer.confirmed:
            facts.append(f"{point.label.lower()}: {known_value(point, answer)}")
    if facts:
        sentences.append("Known so far: " + "; ".join(facts[:8]) + ".")
    view = EligView.from_dict(state.eligibility)
    if view:
        text = view.outcome.replace("_", " ")
        sentences.append(f"Eligibility: {text}" + (f" ({view.summary})." if view.summary else "."))
    if objections:
        parts = [
            f"{o['kind'].replace('_', ' ')} ({'resolved' if o['resolved'] else 'not resolved'})"
            for o in objections
        ]
        sentences.append("Concerns: " + ", ".join(parts) + ".")
    if state.notes:
        sentences.append("Open questions: " + "; ".join(state.notes[:3]) + ".")
    ending = {
        "closed": "The conversation is closed"
        + (f" ({state.closed_reason.replace('_', ' ')})" if state.closed_reason else "")
        + ".",
        "handover": "The student is waiting for a counsellor.",
        "done": "All questions were answered.",
        "paused": "The student asked to continue later.",
    }.get(state.stage)
    if ending:
        sentences.append(ending)
    return " ".join(sentences)


def by_rules(data: AnalysisInput) -> AnalysisResult:
    objections = rules_objections(data)
    return AnalysisResult(
        summary=rules_summary(data, objections),
        sentiment=rules_sentiment(data, objections),
        objections=objections,
        next_best_action=rules_action(data),
        method="rules",
    )


# ---------------------------------------------------------------------------------------
# Checking the AI's analysis
# ---------------------------------------------------------------------------------------
def check(ai: AiConversationAnalysis, data: AnalysisInput) -> AnalysisResult:
    rules = by_rules(data)
    dropped: list[str] = []

    summary = _flat(ai.summary)
    unknown = sorted(n for n in numbers_in(summary) if n not in allowed_numbers(data))
    if not summary:
        summary = rules.summary
        dropped.append("summary: empty, the rules summary is used")
    elif len(summary) > MAX_SUMMARY:
        summary = rules.summary
        dropped.append("summary: too long, the rules summary is used")
    elif unknown:
        summary = rules.summary
        shown = ", ".join(f"{n:g}" for n in unknown[:3])
        dropped.append(f"summary: number not in the conversation ({shown}), rules summary used")

    sentiment = (ai.sentiment or "").strip().lower()
    if data.stopped:
        sentiment = OPT_OUT
    elif sentiment == OPT_OUT:
        sentiment = NEGATIVE
        dropped.append("sentiment: opt_out without a stop word, kept as negative")
    elif sentiment not in SENTIMENTS:
        dropped.append(f"sentiment: unknown '{ai.sentiment}', the rules value is used")
        sentiment = rules.sentiment

    objections: list[dict[str, Any]] = []
    seen = set()
    for item in ai.objections:
        kind = (item.kind or "").strip().lower()
        if kind not in O.KINDS:
            if kind:
                dropped.append(f"objection: unknown type '{item.kind}'")
            continue
        if kind in seen:
            continue
        seen.add(kind)
        objections.append({"kind": kind, "resolved": bool(item.resolved),
                           "note": _flat(item.note)[:200] or None, "by": "ai"})  # fmt: skip
    for item in rules.objections:  # the ones the agent recorded always stay
        if item["kind"] not in seen:
            objections.append(item)

    action = (ai.next_best_action or "").strip().lower()
    if action not in NEXT_ACTIONS:
        dropped.append(f"next action: unknown '{ai.next_best_action}', the rules action is used")
        action = rules.next_best_action
    certain = certain_action(data)
    if certain and action != certain:
        dropped.append(f"next action: '{action}' replaced by '{certain}' (certain outcome)")
        action = certain

    facts = []
    for fact in ai.key_facts:
        text = _flat(fact).strip("\"'")[:MAX_FACT]
        if not text:
            continue
        if student_message_with(data.lines, text) is None:
            dropped.append(f"key fact: not the student's words ('{text[:60]}')")
            continue
        if text not in facts:
            facts.append(text)
        if len(facts) == MAX_FACTS:
            break

    answers = check_answers(ai.answers, data, dropped)
    return AnalysisResult(
        summary=summary,
        sentiment=sentiment,
        objections=objections,
        next_best_action=action,
        key_facts=facts,
        answers=answers,
        method="ai",
        dropped=dropped,
    )


def check_answers(
    items: list[AiMissedAnswer], data: AnalysisInput, dropped: list[str]
) -> list[tuple[Found, int]]:
    allowed = set(open_points(data))
    result: list[tuple[Found, int]] = []
    for item in items:
        code = (item.data_point or "").strip()
        point = data.setup.points.get(code)
        if point is None or code not in allowed:
            dropped.append(f"answer {code or '?'}: not an open question")
            continue
        if any(f.code == code for f, _ in result):
            continue
        if item.confidence < AI_MIN_CONFIDENCE:
            dropped.append(f"answer {code}: confidence too low")
            continue
        message_id = student_message_with(data.lines, item.quote)
        if message_id is None:
            dropped.append(f"answer {code}: the quote is not in any student message")
            continue
        confidence = min(item.confidence, AI_MAX_CONFIDENCE)
        quote = _flat(item.quote)[:200]
        if point.value_type == "choice":
            option = (item.option_code or "").strip()
            if not point.option(option):
                dropped.append(f"answer {code}: unknown option '{item.option_code}'")
                continue
            found = Found(code, option_code=option, text=quote, confidence=confidence, how="ai")
        elif point.value_type == "number":
            low, high = NUMBER_RANGES.get(code, (0, 10_000_000))
            if item.number is None or not low <= item.number <= high:
                dropped.append(f"answer {code}: number missing or out of range")
                continue
            found = Found(code, number=float(item.number), text=quote, confidence=confidence,
                          how="ai")  # fmt: skip
        else:
            text = _flat(item.text)[:200] or quote
            found = Found(code, text=text, confidence=confidence, how="ai")
        result.append((found, message_id))
    return result
