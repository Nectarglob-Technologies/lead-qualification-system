"""Step 20: the facts the engagement and override rules read."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from app.services.scoring import facts as F

NOW = datetime(2026, 11, 25, 12, 0, tzinfo=UTC)


def at(minutes: float) -> datetime:
    return NOW - timedelta(days=1) + timedelta(minutes=minutes)


def chat():
    return [
        F.Msg("agent", at(0), "Hi Rahul, which course?"),
        F.Msg("student", at(10), "online mba in marketing", understood={"intent": "answer"}),
        F.Msg("agent", at(11), "Great. Graduation %?"),
        F.Msg("agent", at(11), "(a second agent message)"),
        F.Msg("student", at(41), "what are the fees?", understood={"intent": "question"}),
        F.Msg("agent", at(42), "Rs 1.2 lakh"),
        F.Msg("student", at(42 + 90), "EMI works", typed=False),
    ]


def test_reply_minutes_is_the_median_wait():
    # waits: 10, 30 (from the last agent message), 90 -> median 30
    assert F.reply_minutes(chat()) == 30
    assert F.reply_minutes([F.Msg("agent", at(0))]) is None
    assert F.reply_minutes([F.Msg("student", at(0)), F.Msg("student", at(5))]) is None


def test_compute():
    facts = F.compute(
        chat(),
        now=NOW,
        last_inbound_at=NOW - timedelta(days=8, hours=3),
        last_two_way_at=NOW - timedelta(days=22),
        sentiment="positive",
        objections=[{"kind": "fees_high", "resolved": True}],
        eligibility="needs_review",
        answers={"fee_fit": "emi", "start_intake": None},
    )
    assert facts["reply_minutes"] == 30
    assert facts["student_questions"] == 1
    assert facts["avg_reply_words"] == 4  # typed only: 4 and 4 words; the button is left out
    assert facts["call_seconds"] is None
    assert facts["days_since_last_inbound"] == 8
    assert facts["days_since_two_way"] == 22
    assert facts["sentiment"] == "positive"
    assert facts["unresolved_objection"] is False
    assert facts["eligible"] is True
    assert facts["not_interested"] is False
    assert facts["fee_fit"] == "emi"
    assert "start_intake" not in facts


def test_unknowns_stay_unknown():
    facts = F.compute([], now=NOW)
    for name in ("reply_minutes", "student_questions", "avg_reply_words",
                 "days_since_last_inbound", "days_since_two_way", "sentiment",
                 "unresolved_objection", "eligible"):  # fmt: skip
        assert facts[name] is None, name


def test_close_reasons():
    assert F.compute([], now=NOW, close_reason="opted_out")["sentiment"] == "opt_out"
    assert F.compute([], now=NOW, close_reason="enrolled_elsewhere")["not_interested"] is True
    assert F.compute([], now=NOW, eligibility="not_eligible")["eligible"] is False
    open_one = [{"kind": "fees_high", "resolved": False}]
    assert F.compute([], now=NOW, objections=open_one)["unresolved_objection"] is True


def test_knowledge_and_objection_count_as_questions():
    msgs = [
        F.Msg("student", at(0), "x", understood={"knowledge": {"status": "answered"}}),
        F.Msg("student", at(1), "too costly", understood={"objection": "fees_high"}),
        F.Msg("student", at(2), "yes", understood={"intent": "answer"}),
    ]
    assert F.compute(msgs, now=NOW)["student_questions"] == 2


def test_email_clicks_pass_through_and_are_unknown_when_never_emailed():
    assert F.compute([], now=NOW)["email_clicks_7d"] is None
    assert F.compute([], now=NOW, email_clicks_7d=0)["email_clicks_7d"] == 0
    assert F.compute([], now=NOW, email_clicks_7d=2)["email_clicks_7d"] == 2
