"""Choosing the next question, the saved state, and the fixed phrases (Step 17a)."""

from __future__ import annotations

from tests.agent.helpers import seed_setup

from app.services.agent import planner, replies
from app.services.agent.planner import EligView
from app.services.agent.setup import Known, PointInfo, QuestionText
from app.services.agent.state import AgentState

ANSWERED = Known("x", None, None, "conversation")


def plan(setup, known, state=None):
    return planner.plan(setup, known, state or AgentState())


def test_qualification_comes_first():
    assert plan(seed_setup(), {}) == planner.Ask("highest_qualification")


def test_graduation_asked_only_when_the_rules_need_it():
    setup = seed_setup()
    known = {"highest_qualification": Known("graduate", None, "B.Com")}
    state = AgentState(eligibility=EligView("incomplete", missing=["graduation_pct"]).to_dict())
    assert plan(setup, known, state).code == "graduation_pct"
    # 12th pass for a BBA: the graduation % is not needed, so not asked
    state = AgentState(
        eligibility=EligView("eligible", relevant=["highest_qualification"]).to_dict()
    )
    assert plan(setup, {"highest_qualification": Known("12th")}, state).code == "course_clarity"


def test_required_then_optional_in_sort_order():
    setup = seed_setup()
    known = {"highest_qualification": ANSWERED}
    state = AgentState(eligibility=EligView("eligible").to_dict())
    order = []
    for _ in range(10):
        step = plan(setup, known, state)
        if step is None:
            break
        order.append(step.code)
        known[step.code] = ANSWERED
    assert order == [
        "course_clarity",
        "career_goal",
        "fee_fit",
        "decision_maker",
        "start_intake",  # required, by sort order
        "funding_source",  # optional (decision_maker_reachable has no question text)
        "next_step_request",  # wrap-up
    ]


def test_preferred_time_only_when_the_student_wants_a_call():
    setup = seed_setup()
    done = {p: ANSWERED for p in setup.points}
    done.pop("preferred_contact_time")
    state = AgentState(eligibility=EligView("eligible").to_dict())
    done["next_step_request"] = Known("fees_or_details")
    assert plan(setup, done, state) is None
    done["next_step_request"] = Known("callback_or_application")
    assert plan(setup, done, state).code == "preferred_contact_time"


def test_crm_note_answers_are_confirmed_not_asked():
    setup = seed_setup()
    known = {
        "highest_qualification": Known("graduate", None, "B.Com", "crm_note"),
        "fee_fit": Known("loan", None, None, "crm_note"),
    }
    assert plan(setup, known) == planner.Ask("highest_qualification", planner.CONFIRM)
    known["highest_qualification"] = Known("graduate", None, "B.Com", "conversation")
    state = AgentState(eligibility=EligView("eligible").to_dict())
    for code in ("course_clarity", "career_goal"):
        known[code] = ANSWERED
    assert plan(setup, known, state) == planner.Ask("fee_fit", planner.CONFIRM)


def test_counsellor_answers_are_trusted():
    setup = seed_setup()
    known = {"highest_qualification": Known("graduate", None, None, "counsellor")}
    state = AgentState(eligibility=EligView("eligible").to_dict())
    assert plan(setup, known, state).code == "course_clarity"


def test_excluded_and_skipped_questions_are_not_asked():
    setup = seed_setup(excluded=("course_clarity",))
    state = AgentState(eligibility=EligView("eligible").to_dict(), skipped=["career_goal"])
    known = {"highest_qualification": ANSWERED}
    assert plan(setup, known, state).code == "fee_fit"


def test_programme_can_make_an_optional_question_required():
    setup = seed_setup(required={"funding_source": True})
    known = {"highest_qualification": ANSWERED, "course_clarity": ANSWERED}
    state = AgentState(eligibility=EligView("eligible").to_dict())
    assert plan(setup, known, state).code == "career_goal"
    assert "funding_source" in planner.required_open(setup, known)


def test_required_open():
    setup = seed_setup()
    known = {code: ANSWERED for code in setup.points}
    assert planner.required_open(setup, known) == []
    known["fee_fit"] = Known("emi", None, None, "crm_note")  # not confirmed yet
    assert planner.required_open(setup, known) == ["fee_fit"]
    del known["graduation_pct"]  # eligibility answers are decided by the eligibility check
    assert planner.required_open(setup, known) == ["fee_fit"]


def test_a_required_point_without_question_text_does_not_block():
    extra = PointInfo("hidden", "Hidden", "need", "text", required=True)
    setup = seed_setup(extra_points=(extra,))
    known = {code: ANSWERED for code in setup.points if code != "hidden"}
    assert planner.required_open(setup, known) == []


# --- state ---------------------------------------------------------------------------
def test_state_round_trip_and_old_states_still_load():
    state = AgentState(stage="asking", current="fee_fit", asked={"fee_fit": 1})
    state.add_note("what are the fees?")
    assert AgentState.from_dict(state.to_dict()) == state
    old = AgentState.from_dict({"stage": "asking", "unknown_key": 1})
    assert old.stage == "asking" and old.asked == {}
    assert AgentState.from_dict({"stage": "nonsense"}).stage == "asking"
    assert AgentState.from_dict(None).stage == "opening"


def test_notes_are_kept_short_and_without_duplicates():
    state = AgentState()
    for _ in range(3):
        state.add_note("fees?")
    for i in range(20):
        state.add_note(f"question {i}")
    assert state.notes.count("fees?") == 1
    assert len(state.notes) == 10


# --- replies -------------------------------------------------------------------------
def test_question_text_in_the_students_language_falls_back_to_english():
    setup = seed_setup()
    text, quick = replies.question(setup.points["fee_fit"], "hi")
    assert text.startswith("Programmes ki fees")
    assert quick[1] == "EMI chalega"
    text, _ = replies.question(setup.points["course_clarity"], "hi")  # no Hindi text in seed
    assert text == "Which programme and specialisation are you interested in?"


def test_opening_is_honest_about_being_an_ai():
    reply = replies.opening("en", name="Rahul", brand="Yangpoo", programme="Online MBA")
    assert reply.text.startswith("Hi Rahul, this is Yangpoo's admissions assistant (an AI).")
    assert "the Online MBA" in reply.text
    assert reply.quick_replies == ["Yes, still interested", "Not right now", "Stop messages"]
    nameless = replies.opening("en", name=None, brand="Yangpoo", programme=None)
    assert nameless.text.startswith("Hi, this is") and "our programmes" in nameless.text
    hindi = replies.opening("hi", name="Amit", brand="Yangpoo", programme="Online MBA")
    assert "(ek AI)" in hindi.text


def test_confirmation_shows_the_noted_answer():
    setup = seed_setup()
    reply = replies.confirm(setup.points["graduation_pct"], Known(None, 64, None, "crm_note"), "en")
    assert reply.text == "Our notes say: Graduation percentage: 64%. Is that right?"
    assert reply.quick_replies == ["Yes", "No"]
    reply = replies.confirm(setup.points["decision_maker"], Known("parents"), "hi")
    assert "Who decides: Parents decide" in reply.text and reply.quick_replies[0] == "Haan"


def test_offer_and_not_eligible_texts():
    offer = replies.offer(
        "en", programme="Online BBA", enquired="Online MBA", summary="12th pass is below Graduate"
    )
    assert offer.text == (
        "Thanks for sharing. The Online MBA isn't a match for your profile (12th pass is below "
        "Graduate), but our Online BBA would fit well. Would you like to hear about it?"
    )
    closing = replies.not_eligible("en", enquired=None, summary="")
    assert closing.text.startswith("Thank you for sharing. None of our current programmes")


def test_every_hindi_phrase_has_the_same_placeholders_as_english():
    import string

    for key, english in replies.PHRASES["en"].items():
        hindi = replies.PHRASES["hi"].get(key)
        if hindi is None:
            continue
        names = {f for _, f, _, _ in string.Formatter().parse(english) if f}
        assert names == {f for _, f, _, _ in string.Formatter().parse(hindi) if f}, key
    question = QuestionText("Q?", ("A",))
    assert question.quick_replies == ("A",)
