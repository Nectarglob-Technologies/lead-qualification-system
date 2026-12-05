"""Step 17b building blocks: answer checks, objection words, the handover note."""

from __future__ import annotations

import pytest
from tests.agent.helpers import APPROVALS, FEE_SHEET, seed_setup

from app.services.agent import answers as A
from app.services.agent import objections as O
from app.services.agent.handover import build_note
from app.services.agent.planner import EligView
from app.services.agent.setup import Known
from app.services.agent.state import AgentState

PASSAGES = [FEE_SHEET, APPROVALS]


def check(answer, used=(1,), answerable=True):
    return A.check(
        A.AiAnswerOut(answerable=answerable, answer=answer, used_passages=list(used)), PASSAGES
    )


# --- the answer checks -----------------------------------------------------------------
def test_a_correct_answer_passes_with_its_sources():
    result = check("The Online MBA costs Rs 1,60,000 for 24 months, with EMI from Rs 6,700.")
    assert result.status == A.ANSWERED
    assert result.sources == [FEE_SHEET.source()]
    assert result.sources[0]["title"] == "Online MBA fee sheet 2026"


def test_numbers_written_differently_still_match():
    assert check("The fee is ₹160000 in total.").status == A.ANSWERED
    assert check("EMI starts at ₹6,700.00 a month.").status == A.ANSWERED


@pytest.mark.parametrize(
    "answer",
    [
        "The fee is Rs 1,50,000.",  # made up
        "EMI from Rs 5,000 a month.",  # made up
        "The course takes 18 months.",  # made up
        "The fee is Rs.2,00,000 only.",  # made up, written after "Rs."
        "About 1.6 lakh in total.",  # rounded / converted
    ],
)
def test_a_number_not_in_the_passages_is_blocked(answer):
    result = check(answer)
    assert result.status == A.BLOCKED
    assert result.reason.startswith("number not in the passages")


def test_numbers_must_be_in_a_cited_passage():
    # 24 is in the fee sheet, but only the FAQ is cited
    assert check("The degree takes 24 months.", used=(2,)).status == A.BLOCKED
    assert check("The degree takes 24 months.", used=(1,)).status == A.ANSWERED


@pytest.mark.parametrize("used", [(), (3,), (0,), (1, 5)])
def test_a_missing_or_invented_citation_is_blocked(used):
    result = check("It is UGC-entitled.", used=used)
    assert result.status == A.BLOCKED
    assert result.reason == "no valid passage cited"


@pytest.mark.parametrize(
    "answer",
    [
        "Admission is guaranteed for graduates.",
        "We offer 100% placement.",
        "You can get a discount if you join now.",
        "A scholarship is available.",
        "Placement is assured.",
    ],
)
def test_promise_words_are_blocked(answer):
    assert check(answer).status == A.BLOCKED


def test_not_answerable_or_empty_is_no_answer():
    assert check("", answerable=True).status == A.NO_ANSWER
    assert check("Something", answerable=False).status == A.NO_ANSWER


def test_too_long_is_blocked():
    assert check("The degree is valid. " * 40, used=(2,)).reason == "too long"


def test_about_fees():
    assert A.about_fees("EMI from Rs 6,700")
    assert A.about_fees("Total ₹1,60,000")
    assert not A.about_fees("It is UGC-entitled.")


def test_same_question():
    assert A.same_question("Is there a hostel?", "do you have a hostel")
    assert A.same_question("hostel facility hai kya?", "Is there a hostel facility?")
    assert not A.same_question("Is there a hostel?", "What is the fee?")
    assert not A.same_question("", "What is the fee?")


def test_prompt_values():
    values = A.prompt_values(
        "kitni fees hai?", PASSAGES, language="hi", brand="Yangpoo", programme="Online MBA"
    )
    assert values["language"].startswith("Hinglish")
    assert values["task"] == "Answer the student's question."
    assert values["passages"].startswith("[1] Online MBA fee sheet 2026 - Fees\n")
    assert "[2] Programme FAQ - Recognition" in values["passages"]
    worry = A.prompt_values(
        "too expensive", PASSAGES, language="en", brand="Y", programme=None, objection="fees"
    )
    assert "EMI, instalment and loan" in worry["task"]
    assert worry["programme"] == "our programmes"


def test_translation_check():
    original = "Which programme and specialisation are you interested in?"
    good = A.TranslationOut(text="Aap kaun sa programme aur specialisation lena chahte hain?")
    assert A.check_translation(original, good) == good.text
    assert A.check_translation(original, A.TranslationOut(text="")) is None
    assert A.check_translation("Pay within 30 days?", A.TranslationOut(text="45 din?")) is None
    assert A.check_translation("Hi?", A.TranslationOut(text="x" * 200)) is None


def test_answer_prompt_file_renders():
    pytest.importorskip("fastapi")
    from app.ai.prompts import load_prompt

    prompt = load_prompt("conversation_answer")
    assert prompt.ref == "conversation_answer@1"
    values = A.prompt_values("fees?", PASSAGES, language="en", brand="Y", programme="MBA")
    assert "Online MBA total fee" in prompt.render(**values)
    assert load_prompt("conversation_translate").render(text="Q?", language="English")


# --- objections ------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("Too expensive", O.FEES),
        ("bahut mehenga hai", O.FEES),
        ("fees zyada hai yaar", O.FEES),
        ("I don't have time, busy with job", O.TIME),
        ("job ke saath time kaise manage hoga", O.TIME),
        ("Is it UGC approved?", O.RECOGNITION),
        ("is this degree valid for govt jobs", O.RECOGNITION),
        ("is an online degree worth it?", O.ONLINE_VALUE),
        ("will I get a job after this?", O.PLACEMENT),
        ("placement milega kya", O.PLACEMENT),
        ("I need to ask my father first", O.FAMILY),
        ("papa se puchna padega", O.FAMILY),
        ("let me think about it", O.THINKING),
        ("soch ke batata hoon", O.THINKING),
    ],
)
def test_objection_types(text, kind):
    assert O.detect(text).kind == kind


@pytest.mark.parametrize(
    "text",
    ["not expensive at all", "it's not that costly", "mehenga nahi hai", "EMI works", "Graduate"],
)
def test_not_an_objection(text):
    assert O.detect(text) is None


def test_no_followed_by_a_worry_is_still_a_worry():
    assert O.detect("no, it's too expensive").kind == O.FEES


def test_family_is_an_answer_when_asked_who_decides():
    assert O.detect("I'll ask my parents", current="decision_maker") is None
    assert O.detect("I need to ask my father first").kind == O.FAMILY


@pytest.mark.parametrize(
    "text", ["I can't afford it even with EMI", "EMI bhi nahi ho payega", "even with a loan no"]
)
def test_even_with_emi(text):
    found = O.detect(text)
    assert found.kind == O.FEES and found.even_with_emi


def test_objection_from_ai_and_texts():
    assert O.from_ai("placement").detected_by == "ai"
    assert O.from_ai("weather") is None
    assert O.opening(O.FEES, "hi").startswith("Samajh sakta hoon")
    assert O.search_query(O.FEES, "Online MBA").startswith("Online MBA fees EMI")
    assert O.search_query(O.FAMILY, "Online MBA") is None
    for kind in O.KINDS:
        assert O.opening(kind, "en") and O.opening(kind, "hi")


# --- handover note ---------------------------------------------------------------------
def test_handover_note():
    setup = seed_setup()
    state = AgentState(
        turns=7,
        notes=["Is there a hostel?"],
        objections=["fees"],
        eligibility=EligView("eligible", summary="Graduate meets Graduate").to_dict(),
    )
    known = {
        "highest_qualification": Known("graduate", None, "B.Com"),
        "graduation_pct": Known(None, 64, "64%"),
        "decision_maker": Known("parents", None, None, "crm_note"),
        "preferred_contact_time": Known(None, None, "After 7 pm"),
    }
    note = build_note(state, setup, known, "asked_for_person")
    assert note["reason_text"] == "The student asked to talk to a person"
    assert note["preferred_time"] == "After 7 pm"
    assert note["answers"]["Highest qualification"] == "Graduate"
    assert note["answers"]["Graduation percentage"] == "64%"
    assert note["answers"]["Who decides"] == "Parents decide (from CRM notes, not confirmed)"
    assert note["open_questions"] == ["Is there a hostel?"]
    assert note["objections"] == ["fees"]
    assert note["eligibility"] == "eligible"
    assert note["student_messages"] == 7
