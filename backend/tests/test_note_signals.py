"""Dispositions and counsellor notes (Step 13), no database."""

from __future__ import annotations

from datetime import date

import pytest

from app.services.note_signals import NoteSignals, normalise_disposition, rule_signals

TODAY = date(2026, 11, 21)


@pytest.mark.parametrize(
    ("raw", "code", "count"),
    [
        ("Call back later", "call_back_later", 1),
        ("Interested, follow-up missed", "call_back_later", 1),
        ("RNR x3", "no_answer", 3),
        ("No answer (2 attempts)", "no_answer", 2),
        ("Switched off", "not_reachable", 1),
        ("NI", "not_interested", 1),
        ("Not interested", "not_interested", 1),
        ("Joined another institute", "joined_elsewhere", 1),
        ("Fees too high", "fees_too_high", 1),
        ("Busy - exams", "busy", 1),
        ("Wrong number", "wrong_number", 1),
        ("DND", "dnd", 1),
        ("Enrolled", "enrolled", 1),
        ("Evening call", "unknown", 1),  # 'ni' inside a word does not count
        ("", "unknown", 0),
    ],
)
def test_dispositions(raw, code, count):
    assert normalise_disposition(raw) == (code, count)


def found(note: str) -> dict:
    return rule_signals(note, TODAY).model_dump(mode="json", exclude_defaults=True)


def test_walkthrough_notes():
    assert found("Father decides, budget below 1L") == {
        "decision_maker": "parents",
        "budget_inr": 100000,
        "fee_concern": True,
        "confidence": 0.7,
    }
    priya = found("comparing with NMIMS, call after 20 Oct")
    assert priya["comparing_institutes"] == ["NMIMS"] and priya["contact_after"] == "2026-10-20"
    assert found("Fee too high, call after Diwali")["contact_after"] == "2026-11-08"
    weekend = found("Father will decide, call on weekend")
    assert weekend["decision_maker"] == "parents" and weekend["preferred_contact_time"] == "weekend"
    assert len(found("Comparing with Amity and NMIMS")["comparing_institutes"]) == 2
    govt = found("Wants govt job, asked if online MBA is valid")
    assert govt["career_goal"] == "government job" and govt["validity_concern"] is True
    assert found("Said don't call again")["opt_out"] is True


def test_more_notes():
    assert found("Wants to join January batch")["near_intake"] is True
    company = found("budget 1.5 lakh max, company may sponsor approval pending")
    assert company["decision_maker"] == "employer" and company["budget_inr"] == 150000
    assert found("Busy with exams, call after 15th March")["contact_after"] == "2027-03-15"
    assert found("call after 7 pm")["preferred_contact_time"] == "after 7 pm"
    assert found("") == {"confidence": 0.7}


def test_empty_signals_mean_nothing_found():
    assert not NoteSignals().found_anything()
    assert NoteSignals(fee_concern=True).found_anything()
