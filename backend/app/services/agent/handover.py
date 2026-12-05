"""The handover note for the counsellor (Step 17b): a fixed format, no AI.

Saved in the conversation state and in the audit row of the handover, so the counsellor sees
at once why the student is waiting, when to call, what is known and what is still open.
"""

from __future__ import annotations

from typing import Any

from app.services.agent.planner import EligView
from app.services.agent.replies import known_value
from app.services.agent.setup import DP_CONTACT_TIME, Known, Setup
from app.services.agent.state import AgentState

REASONS = {
    "asked_for_person": "The student asked to talk to a person",
    "callback_requested": "The student asked for a call",
    "turn_limit": "The conversation reached its message limit",
    "unclear_offer": "No clear answer to the offer of another programme",
    "unanswered_question": "A question the knowledge base could not answer, asked again",
    "repeated_objection": "The student raised the same concern again after it was answered",
}


def build_note(
    state: AgentState, setup: Setup, known: dict[str, Known], reason: str
) -> dict[str, Any]:
    answers = {}
    for point in setup.ordered():
        answer = known.get(point.code)
        if answer is None:
            continue
        value = known_value(point, answer)
        if not answer.confirmed:
            value += " (from CRM notes, not confirmed)"
        answers[point.label] = value
    time = known.get(DP_CONTACT_TIME)
    view = EligView.from_dict(state.eligibility)
    return {
        "reason": reason,
        "reason_text": REASONS.get(reason, reason.replace("_", " ")),
        "programme": setup.programme_name or setup.programme_code,
        "preferred_time": time.text if time else None,
        "answers": answers,
        "open_questions": list(state.notes),
        "objections": list(state.objections),
        "eligibility": view.outcome if view else None,
        "eligibility_summary": view.summary if view else None,
        "qualified": state.qualified,
        "student_messages": state.turns,
    }
