"""The AI's handover note (a record) shown to counsellors as text."""

import pytest

pytest.importorskip("sqlalchemy")

from app.services.handoff_service import format_handover_note  # noqa: E402

NOTE = {
    "reason": "asked_for_person",
    "reason_text": "Asked to talk to a person",
    "programme": "Online MBA",
    "preferred_time": "Evening after 6",
    "answers": {"Highest qualification": "Graduate (B.Com), 62%", "Budget": "Up to 2 lakh"},
    "open_questions": ["Is there an EMI option?"],
    "objections": [],
    "eligibility": "eligible",
    "eligibility_summary": "Eligible: graduation meets the 50% minimum",
    "qualified": True,
    "student_messages": 7,
    "summary": "Working professional, wants a call about fees.",
    "next_best_action_label": "Call this evening",
    "key_facts": ["call me after 6"],
}


def test_a_note_record_becomes_readable_lines():
    assert format_handover_note(NOTE).splitlines() == [
        "Reason: Asked to talk to a person",
        "Programme: Online MBA",
        "Preferred time: Evening after 6",
        "Answers:",
        "- Highest qualification: Graduate (B.Com), 62%",
        "- Budget: Up to 2 lakh",
        "Open questions: Is there an EMI option?",
        "Eligibility: Eligible: graduation meets the 50% minimum",
        "Summary: Working professional, wants a call about fees.",
        "Next best action: Call this evening",
        "Student said: call me after 6",
    ]


def test_empty_parts_are_left_out():
    note = {"reason": "callback_requested", "preferred_time": None, "answers": {"Budget": None}}
    assert format_handover_note(note) == "Reason: callback_requested"


@pytest.mark.parametrize(
    ("note", "expected"),
    [(None, None), ({}, None), ("Asked for a call", "Asked for a call"), ("  ", None)],
)
def test_text_stays_text_and_nothing_stays_nothing(note, expected):
    assert format_handover_note(note) == expected
