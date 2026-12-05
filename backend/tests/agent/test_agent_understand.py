"""Reading student messages with rules (Step 17a), and checking what the AI returns."""

from __future__ import annotations

from datetime import date

import pytest
from tests.agent.helpers import TODAY, seed_setup

from app.services.agent import understand as U

SETUP = seed_setup()


def read(text, current):
    return U.understand_rules(text, SETUP, TODAY, current=current)


def option(text, current):
    found = read(text, current).answer_for(current)
    return found.option_code if found else None


# --- quick replies and words, English / Hindi / Hinglish -------------------------------
@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Full fee is fine", "full_fee"),
        ("EMI works", "emi"),
        ("EMI chalega", "emi"),
        ("monthly installments would be better", "emi"),
        ("Need a loan", "loan"),
        ("Loan chahiye", "loan"),
        ("Too expensive", "cannot_afford"),
        ("bahut mehenga hai", "cannot_afford"),
        ("Full fee theek hai", "full_fee"),
    ],
)
def test_fee_fit(text, expected):
    assert option(text, "fee_fit") == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Myself", "self"),
        ("Khud", "self"),
        ("With family", "self_with_family"),
        ("I'll discuss with my wife", "self_with_family"),
        ("Family ke saath", "self_with_family"),
        ("Parents decide", "parents"),
        ("my papa decides", "parents"),
        ("Employer", "employer_pending"),
        ("need my manager's approval", "employer_pending"),
    ],
)
def test_decision_maker(text, expected):
    assert option(text, "decision_maker") == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Promotion", "clear_goal"),
        ("Career switch", "clear_goal"),
        ("Job ke liye degree", "clear_goal"),
        ("want to upskill", "upskilling"),
        ("no specific goal", "none"),
    ],
)
def test_career_goal(text, expected):
    assert option(text, "career_goal") == expected


def test_quick_reply_is_most_confident():
    found = read("EMI works", "fee_fit").answer_for("fee_fit")
    assert found.confidence == 1.0
    assert found.how == "quick_reply"


def test_negated_option_is_ignored():
    assert option("not a loan, EMI please", "fee_fit") == "emi"
    assert option("loan nahi chahiye, full fee", "fee_fit") == "full_fee"


def test_two_different_answers_are_a_conflict():
    result = read("EMI or maybe a loan", "fee_fit")
    assert result.conflict is True
    assert U.needs_ai("EMI or maybe a loan", result, "fee_fit")


def test_a_match_inside_a_longer_one_is_not_a_conflict():
    result = read("Parents decide", "decision_maker")
    assert result.conflict is False
    assert result.answer_for("decision_maker").option_code == "parents"


# --- numbers ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("text", "number", "shown"),
    [
        ("around 64%", 64, "64%"),
        ("64", 64, "64%"),
        ("I got 64 percent", 64, "64%"),
        ("lagbhag 70% aaye the", 70, "70%"),
        ("7.8 CGPA", 7.8, "7.8 CGPA"),
        ("cgpa is 8.2", 8.2, "8.2 CGPA"),
        ("B.Com 2019, around 64%", 64, "64%"),
    ],
)
def test_graduation_percentage(text, number, shown):
    found = read(text, "graduation_pct").answer_for("graduation_pct")
    assert found.number == number
    assert found.text == shown


@pytest.mark.parametrize("text", ["85% in 12th", "2019", "not sure", "150%"])
def test_not_a_graduation_percentage(text):
    assert read(text, "graduation_pct").answer_for("graduation_pct") is None


@pytest.mark.parametrize(
    ("text", "years"),
    [
        ("4 years", 4),
        ("4 saal", 4),
        ("6 months", 0.5),
        ("5+ years", 5),
        ("Not working", 0),
        ("fresher", 0),
        ("Less than 2 years", 1),
        ("2-5 years", 2),
        ("3", 3),
    ],
)
def test_work_experience(text, years):
    found = U.read_experience(text, current=True)
    assert found is not None and found[0] == years


def test_experience_not_taken_from_age():
    assert U.read_experience("I am 25 years old", current=False) is None
    assert U.read_age("I am 25 years old", current=False) == 25


# --- qualification ---------------------------------------------------------------------
@pytest.mark.parametrize(
    ("text", "level", "shown"),
    [
        ("Graduate", "graduate", "Graduate"),
        ("12th", "12th", "12th"),
        ("B.Com 2019", "graduate", "B.Com"),
        ("BA", "graduate", "BA"),
        ("MBA", "postgraduate", "MBA"),
        ("Diploma", "diploma", "Diploma"),
        ("B.Com final year", "12th", "B.Com (final year)"),
        ("pursuing BBA", "12th", "BBA (final year)"),
        ("doing B.Sc, 2nd year", "12th", "B.Sc (pursuing)"),
        ("completed B.Com, pursuing MBA", "graduate", "MBA (final year)"),
        ("MBA 2018", "postgraduate", "MBA"),
        ("maine B.Com kiya hai", "graduate", "B.Com"),
    ],
)
def test_qualification(text, level, shown):
    assert U.read_qualification(text, current=True) == (level, shown)


@pytest.mark.parametrize("text", ["I want to do an MBA", "MBA karna hai", "interested in BBA"])
def test_wanted_course_is_not_a_qualification(text):
    assert U.read_qualification(text, current=True) is None


def test_other_answers_taken_only_when_unmistakable():
    # asked about the course, the student also gives qualification and percentage
    result = read("I did B.Com in 2019 with 64%, want MBA in marketing", "course_clarity")
    assert result.answer_for("highest_qualification").option_code == "graduate"
    assert result.answer_for("graduation_pct").number == 64
    assert result.answer_for("course_clarity").option_code == "programme_and_specialisation"
    assert result.answer_for("specialisation").text == "Marketing"
    # "MBA" alone while asked about the course is the course, not a qualification
    assert read("MBA", "course_clarity").answer_for("highest_qualification") is None


def test_rahul_gives_three_answers_at_once():
    result = read("B.Com 2019, around 64%, 4 years in FMCG sales", "highest_qualification")
    assert result.answer_for("highest_qualification").option_code == "graduate"
    assert result.answer_for("graduation_pct").number == 64
    assert result.answer_for("work_experience_years").number == 4


# --- planned start (from today's date: 23 Nov 2026) ------------------------------------
@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("January", "within_3_months"),
        ("July", "6_to_12_months"),
        ("April", "3_to_6_months"),
        ("next month", "within_3_months"),
        ("Later", "6_to_12_months"),
        ("Not sure", "undecided"),
        ("Pata nahi", "undecided"),
        ("Baad mein", "6_to_12_months"),
        ("July 2028", "over_12_months"),
    ],
)
def test_start_intake(text, expected):
    assert option(text, "start_intake") == expected


def test_may_the_word_is_not_may_the_month():
    assert option("I may start soon, not sure", "start_intake") == "undecided"
    assert option("May", "start_intake") == "3_to_6_months"


def test_months_until():
    assert U.months_until(1, date(2026, 11, 23)) == 2
    assert U.months_until(11, date(2026, 11, 23)) == 0
    assert U.months_until(7, date(2026, 11, 23), 2027) == 8


# --- which course ----------------------------------------------------------------------
@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("MBA in marketing", "programme_and_specialisation"),
        ("Online MBA", "course_type_only"),
        ("HR", "programme_and_specialisation"),
        ("not sure, still exploring", "exploring"),
        ("the same one I enquired about", "course_type_only"),
    ],
)
def test_course_clarity(text, expected):
    assert option(text, "course_clarity") == expected


def test_it_the_word_is_not_it_the_specialisation():
    assert U.find_specialisation("I like it", SETUP) is None
    assert U.find_specialisation("MBA in IT", SETUP) == "IT"


# --- text answers, yes/no, questions, language -----------------------------------------
def test_text_answer():
    found = read("After 7 pm", "preferred_contact_time").answer_for("preferred_contact_time")
    assert found.text == "After 7 pm"
    assert read("yes", "preferred_contact_time").answer_for("preferred_contact_time") is None


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Yes", True),
        ("haan ji", True),
        ("sahi hai", True),
        ("No", False),
        ("nahi", False),
        ("Pata nahi", None),
        ("not sure", None),
        ("B.Com", None),
    ],
)
def test_yes_no(text, expected):
    assert U.yes_no(text) is expected


def test_own_question_is_noted_not_answered():
    result = read("what are the fees?", "career_goal")
    assert result.intent == "question"
    assert result.question == "what are the fees?"
    assert not U.needs_ai("what are the fees?", result, "career_goal")


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("maine B.Com kiya hai 2020 mein", "hi"),
        ("EMI chalega", "hi"),
        ("I completed my graduation in 2019", "en"),
        ("Yes", None),
        ("मुझे MBA करना है", "hi"),
    ],
)
def test_language(text, expected):
    assert U.detect_language(text) == expected


def test_opening_reply():
    assert U.opening_reply("Yes, still interested") == "interested"
    assert U.opening_reply("Not right now") == "not_now"
    assert U.opening_reply("Abhi nahi") == "not_now"
    assert U.opening_reply("B.Com 2019") is None


# --- when to ask the AI ----------------------------------------------------------------
def test_ai_is_not_asked_when_the_rules_answered():
    text = "EMI works"
    assert not U.needs_ai(text, read(text, "fee_fit"), "fee_fit")


def test_ai_is_asked_for_an_unclear_answer():
    text = "I studied commerce at Delhi University"
    assert U.needs_ai(text, read(text, "highest_qualification"), "highest_qualification")


@pytest.mark.parametrize("text", ["ok", "hmm", "?", "👍"])
def test_ai_is_not_asked_for_tiny_replies(text):
    assert not U.needs_ai(text, read(text, "fee_fit"), "fee_fit")


# --- what the AI returns is checked ----------------------------------------------------
def test_ai_answers_are_checked_against_the_setup():
    data = U.AiUnderstanding(
        language="hi",
        intent="answer",
        answers=[
            U.AiAnswer(
                data_point="highest_qualification", option_code="graduate", confidence=0.95
            ),  # fmt: skip
            U.AiAnswer(data_point="fee_fit", option_code="free", confidence=0.9),  # no such option
            U.AiAnswer(data_point="graduation_pct", number=640, confidence=0.9),  # impossible
            U.AiAnswer(data_point="made_up", text="x", confidence=0.9),  # unknown data point
            U.AiAnswer(data_point="career_goal", option_code="clear_goal", confidence=0.4),  # low
            U.AiAnswer(data_point="decision_maker", option_code="self", confidence=0.9),
        ],
    )
    allowed = {"highest_qualification", "fee_fit", "graduation_pct", "made_up", "career_goal"}
    result = U.apply_ai(data, SETUP, allowed)
    assert [(a.code, a.option_code) for a in result.answers] == [
        ("highest_qualification", "graduate")
    ]  # decision_maker was not an open question
    assert result.answers[0].confidence == U.AI_MAX_CONFIDENCE
    assert result.answers[0].how == "ai"
    assert result.language == "hi"
    assert result.intent == "answer"


def test_ai_unknown_intent_becomes_other():
    result = U.apply_ai(U.AiUnderstanding(intent="buy now!!"), SETUP, set())
    assert result.intent == "other"


def test_ai_prompt_values():
    values = U.ai_prompt_values(
        "I studied commerce", SETUP, "highest_qualification", ["fee_fit"], TODAY, "en"
    )
    assert values["today"] == "2026-11-23"
    assert values["question"].startswith("highest_qualification: What is your highest")
    assert "- highest_qualification (choice)" in values["points"]
    assert "emi = Can pay through EMI" in values["points"]
    assert values["message"] == "I studied commerce"


def test_prompt_file_renders():
    pytest.importorskip("fastapi")
    from app.ai.prompts import load_prompt

    prompt = load_prompt("conversation_understand")
    assert prompt.ref == "conversation_understand@2"
    values = U.ai_prompt_values("hi", SETUP, "fee_fit", [], TODAY, "en")
    assert "Student message:\nhi" in prompt.render(**values)
