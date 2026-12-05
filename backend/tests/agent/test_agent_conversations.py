"""Whole conversations with the agent (Step 17a), no database, no Azure.

The questions setup comes from the real seed; eligibility from the real Step 16 engine with
test programmes (Online MBA: graduate with 50%, final-year students allowed; Online BBA: 12th).
The AI is played by ScriptedAI (prepared answers, or an outage).
"""

from __future__ import annotations

from tests.agent.helpers import BBA, EXEC, MBA, Chat, ScriptedAI, ports_for, seed_setup

import app.services.eligibility as E
from app.services.agent import flow
from app.services.agent.setup import Known


def answers(chat):
    return {code: (k.option_code, k.number, k.text) for code, k in chat.ports.known.items()}


# --- Rahul: eligible, answers everything, wants a call ---------------------------------
def test_rahul_qualifies_and_asks_for_a_call():
    chat = Chat(ports_for(), name="Rahul")
    opening = chat.open()
    assert "(an AI)" in opening and "Online MBA" in opening
    assert "highest qualification" in chat.say("Yes, still interested", quick=True)
    assert "percentage" in chat.say("B.Com 2019")
    assert "programme and specialisation" in chat.say("around 64%")
    chat.say("MBA in marketing")
    chat.say("Promotion", quick=True)
    chat.say("EMI works", quick=True)
    chat.say("Myself", quick=True)
    reply = chat.say("January", quick=True)
    assert flow.QUALIFIED in chat.actions  # every required question answered, eligible
    assert "fund" in reply
    assert "counsellor to call" in chat.say("Myself", quick=True)
    assert "What time is best" in chat.say("Yes, call me", quick=True)
    assert "counsellor will contact you" in chat.say("After 7 pm", quick=True)

    got = answers(chat)
    assert got["highest_qualification"] == ("graduate", None, "B.Com")
    assert got["graduation_pct"][1] == 64
    assert got["course_clarity"][0] == "programme_and_specialisation"
    assert got["specialisation"][2] == "Marketing"
    assert got["career_goal"][0] == "clear_goal"
    assert got["fee_fit"][0] == "emi"
    assert got["decision_maker"][0] == "self"
    assert got["start_intake"][0] == "within_3_months"
    assert got["funding_source"][0] == "self"
    assert got["next_step_request"][0] == "callback_or_application"
    assert got["preferred_contact_time"][2] == "After 7 pm"
    assert chat.actions.count(flow.ENGAGED) == 1
    assert flow.HANDOVER in chat.actions
    assert chat.state.qualified and chat.state.handover["reason"] == "asked_for_person"
    assert "work_experience_years" not in chat.state.asked  # the MBA has no experience rule


def test_three_answers_in_one_message_skip_three_questions():
    chat = Chat(ports_for())
    chat.open()
    reply = chat.say("Yes! I did B.Com in 2019, around 64%, 4 years in FMCG sales")
    assert reply.endswith("Which programme and specialisation are you interested in?")
    got = answers(chat)
    assert got["highest_qualification"][0] == "graduate"
    assert got["graduation_pct"][1] == 64
    assert got["work_experience_years"][1] == 4


def test_finishes_with_done_when_student_wants_details_only():
    chat = Chat(ports_for(), name="Rahul")
    chat.open()
    for text in ["yes", "Graduate", "64", "Online MBA", "Upskilling", "Full fee is fine",
                 "With family", "July", "Family"]:  # fmt: skip
        chat.say(text)
    reply = chat.say("Send details on WhatsApp", quick=True)
    assert "share the details" in reply
    assert chat.state.stage == "done"
    assert chat.state.handover is None
    assert "preferred_contact_time" not in chat.state.asked


# --- Vikram: 45%, not eligible ---------------------------------------------------------
def test_vikram_not_eligible_anywhere_is_closed_kindly():
    chat = Chat(ports_for(), name="Vikram")
    chat.open()
    chat.say("yes")
    chat.say("Graduate")
    reply = chat.say("45%")
    assert "isn't a match for your profile (Graduation 45% is below the 50% minimum)" in reply
    assert "none of our other programmes fit right now" in reply
    assert chat.state.stage == "closed" and chat.state.closed_reason == "not_eligible"
    assert flow.CLOSE in chat.actions
    assert chat.ports.switched == []
    assert chat.say("ok thanks") == ""  # closed: the agent says nothing more


def test_vikram_offered_another_programme_says_no():
    hrm = (
        E.ProgrammeInfo("TST-HRM", "PG Certificate in HRM", "Test University", "certificate"),
        E.Rule("TST-HRM", min_qualification="graduate", min_graduation_pct=45),
    )
    ports = ports_for(programmes=(MBA, BBA, hrm))
    ports.setups["TST-HRM"] = seed_setup("TST-HRM", "PG Certificate in HRM")
    chat = Chat(ports, name="Vikram")
    chat.open()
    chat.say("yes")
    chat.say("Graduate")
    reply = chat.say("45")
    assert "our PG Certificate in HRM would fit well" in reply
    assert chat.quick_replies == ["Yes", "No"]
    assert "let you know if something suitable" in chat.say("No")
    assert chat.state.closed_reason == "declined_offer"
    assert chat.state.declined == ["TST-HRM"]
    assert ports.programme_code == "TST-MBA"


# --- Sneha: 12th pass, offered the BBA -------------------------------------------------
def test_sneha_rerouted_to_bba_after_saying_yes():
    chat = Chat(ports_for(), name="Sneha")
    chat.open()
    chat.say("yes")
    reply = chat.say("12th", quick=True)
    assert "our Online BBA would fit well" in reply
    assert chat.ports.programme_code == "TST-MBA"  # nothing switched before she says yes
    reply = chat.say("Yes")
    assert reply.startswith("Great, let's look at the Online BBA.")
    assert chat.ports.switched == ["TST-BBA"]
    assert flow.REROUTED in chat.actions
    assert chat.state.eligibility["outcome"] == "eligible"
    assert chat.state.eligibility["programme_code"] == "TST-BBA"
    for text in ["BBA", "Career switch", "EMI works", "Parents decide", "July"]:
        chat.say(text)
    assert flow.QUALIFIED in chat.actions
    assert "graduation_pct" not in chat.state.asked  # not needed for a BBA


def test_unclear_reply_to_an_offer_is_asked_again_then_handed_over():
    chat = Chat(ports_for(), name="Sneha")
    chat.open()
    chat.say("yes")
    chat.say("12th")
    assert "Would you like to hear about the Online BBA?" in chat.say("hmm")
    chat.say("hmm")
    assert chat.state.stage == "handover"
    assert chat.state.handover["reason"] == "unclear_offer"


def test_final_year_student_continues_for_review():
    chat = Chat(ports_for(), name="Priya")
    chat.open()
    chat.say("yes")
    reply = chat.say("B.Com final year")
    assert chat.state.eligibility["outcome"] == "needs_review"  # a counsellor decides
    assert "percentage" in reply  # the % is still asked for the counsellor
    chat.say("70%")
    assert chat.state.eligibility["outcome"] == "needs_review"  # a counsellor decides
    assert chat.state.stage == "asking"
    for text in ["Online MBA", "Promotion", "EMI works", "Myself", "July"]:
        chat.say(text)
    assert chat.state.qualified  # needs_review does not stop qualification


def test_experience_asked_when_the_programme_needs_it():
    chat = Chat(ports_for("TST-EMBA", programmes=(EXEC, MBA)), name="Arjun")
    chat.open()
    chat.say("yes")
    reply = chat.say("Graduate")
    assert "How many years of experience" in reply
    chat.say("5+ years", quick=True)
    assert chat.state.eligibility["outcome"] == "eligible"


def test_lead_without_a_programme_is_offered_the_best_fit():
    chat = Chat(ports_for(None), name="Kiran")
    chat.open()
    chat.say("yes")
    assert "percentage" in chat.say("Graduate")  # graduates are not offered the BBA
    reply = chat.say("64")
    assert "Based on your profile, our Online MBA would fit well" in reply
    chat.say("yes")
    assert chat.ports.programme_code == "TST-MBA"


# --- stop, wrong number, not interested ------------------------------------------------
def test_stop_in_the_middle():
    chat = Chat(ports_for())
    chat.open()
    chat.say("yes")
    chat.say("Graduate")
    assert chat.say("STOP") == "Done. You won't get any more messages from us. Take care!"
    assert chat.actions[-1] == flow.OPT_OUT
    assert chat.state.stage == "closed" and chat.state.closed_reason == "opted_out"
    assert chat.say("hello?") == ""
    assert chat.say("stop") == ""  # no second confirmation
    assert chat.actions.count(flow.OPT_OUT) == 1


def test_stop_after_the_conversation_was_closed_still_opts_out():
    chat = Chat(ports_for(), name="Vikram")
    chat.open()
    for text in ["yes", "Graduate", "45"]:
        chat.say(text)
    assert chat.state.closed_reason == "not_eligible"
    chat.say("please stop messaging me")
    assert chat.actions[-1] == flow.OPT_OUT


def test_stop_button_on_the_opening():
    chat = Chat(ports_for())
    chat.open()
    chat.say("Stop messages", quick=True)
    assert chat.actions == [flow.OPT_OUT]


def test_wrong_number():
    chat = Chat(ports_for())
    chat.open()
    assert "remove this number" in chat.say("Wrong number")
    assert chat.actions == [flow.WRONG_NUMBER]
    assert chat.state.closed_reason == "wrong_number"


def test_not_interested_and_enrolled_elsewhere():
    chat = Chat(ports_for())
    chat.open()
    chat.say("yes")
    assert "thanks for letting us know" in chat.say("not interested").lower()
    assert chat.last.actions[0].data["reason"] == "not_interested"
    chat = Chat(ports_for())
    chat.open()
    assert "congratulations" in chat.say("Already joined another college")
    assert chat.last.actions[0].data["reason"] == "enrolled_elsewhere"


def test_ai_thinks_student_wants_to_stop_we_ask_first():
    ai = ScriptedAI({"please no more of this": {"intent": "stop"}})
    chat = Chat(ports_for(ai=ai))
    chat.open()
    chat.say("yes")
    reply = chat.say("please no more of this")
    assert reply == "Just to check: would you like us to stop messaging you?"
    assert chat.quick_replies == ["Yes, stop", "No, continue"]
    assert flow.OPT_OUT not in chat.actions  # never on the AI's word alone
    assert chat.say("No, continue").startswith("Thanks! Let's continue.")
    assert chat.state.stage == "asking"

    chat = Chat(ports_for(ai=ScriptedAI({"please no more of this": {"intent": "stop"}})))
    chat.open()
    chat.say("yes")
    chat.say("please no more of this")
    chat.say("Yes, stop")
    assert chat.actions[-1] == flow.OPT_OUT


# --- other turns -----------------------------------------------------------------------
def test_not_right_now_pauses_then_resumes():
    chat = Chat(ports_for())
    chat.open()
    assert "check in with you later" in chat.say("Not right now", quick=True)
    assert chat.actions == [flow.NURTURE]
    assert chat.state.stage == "paused"
    reply = chat.say("I'm free now")
    assert reply.startswith("Welcome back!") and "highest qualification" in reply
    assert chat.actions == [flow.NURTURE, flow.ENGAGED]


def test_asking_for_a_person_hands_over_and_stops_the_questions():
    chat = Chat(ports_for())
    chat.open()
    chat.say("yes")
    chat.say("Graduate")
    reply = chat.say("Can I talk to a person?")
    assert reply == ("Sure, I'll ask a counsellor to contact you. What time is best for a call?")
    assert chat.answer("next_step_request").option_code == "callback_or_application"
    chat.say("Weekend", quick=True)
    assert chat.answer("preferred_contact_time").text == "Weekend"
    assert chat.say("ok") == "Thanks! A counsellor will contact you soon."
    assert chat.state.stage == "handover"
    assert chat.actions.count(flow.HANDOVER) == 1


def test_call_me_with_a_time_saves_the_time_too():
    chat = Chat(ports_for())
    chat.open()
    chat.say("yes")
    assert chat.say("please call me after 7 pm") == "Sure, I'll ask a counsellor to contact you."
    assert chat.answer("preferred_contact_time").text == "please call me after 7 pm"


def test_own_question_is_noted_and_the_question_asked_again():
    chat = Chat(ports_for())
    chat.open()
    chat.say("yes")
    reply = chat.say("what are the fees?")
    assert reply.startswith("Good question. I've noted it for your counsellor")
    assert reply.endswith("What is your highest qualification?")
    assert chat.state.notes == ["what are the fees?"]


def test_question_asked_twice_then_skipped_with_not_answered():
    chat = Chat(ports_for())
    chat.open()
    for text in ["yes", "Graduate", "64", "MBA", "Promotion"]:
        chat.say(text)
    assert chat.state.current == "fee_fit"
    assert chat.say("hmm").startswith("Sorry, I didn't quite get that.")
    reply = chat.say("hmm")
    assert "deciding" in reply  # moved on to the next question
    assert chat.answer("fee_fit").option_code == "not_answered"  # 20 points, as configured
    assert "fee_fit" in chat.state.skipped


def test_turn_limit_hands_over():
    chat = Chat(ports_for(), max_turns=5)
    chat.open()
    for _ in range(5):
        chat.say("hmm")
    reply = chat.say("hmm")
    assert reply.startswith("Let me pass you to a counsellor")
    assert chat.state.handover["reason"] == "turn_limit"


def test_crm_note_answers_are_confirmed():
    known = {
        "highest_qualification": Known("graduate", None, "B.Com", "crm_note"),
        "decision_maker": Known("parents", None, None, "crm_note"),
    }
    chat = Chat(ports_for(known=known))
    chat.open()
    reply = chat.say("yes")
    assert reply.endswith("Our notes say: Highest qualification: Graduate. Is that right?")
    chat.say("Yes")
    assert chat.answer("highest_qualification").source == "conversation"  # now confirmed
    for text in ["64", "MBA", "Promotion", "EMI works"]:
        chat.say(text)
    assert "Our notes say: Who decides: Parents decide" in chat.last.replies[0].text
    reply = chat.say("No")
    assert reply.startswith("Thanks for correcting me. Will you be deciding")
    assert chat.ports.discarded == ["decision_maker"]
    chat.say("With family")
    assert chat.answer("decision_maker").option_code == "self_with_family"


def test_crm_note_answer_corrected_directly():
    known = {"highest_qualification": Known("12th", None, None, "crm_note")}
    chat = Chat(ports_for(known=known))
    chat.open()
    chat.say("yes")
    chat.say("No, I'm a graduate")  # not yes/no only: read as the answer itself
    assert chat.answer("highest_qualification").option_code == "graduate"


# --- language --------------------------------------------------------------------------
def test_hinglish_student():
    chat = Chat(ports_for(), name="Amit")
    chat.open()
    reply = chat.say("haan ji interested hoon")
    assert reply.endswith("Aapki highest qualification kya hai?")
    assert chat.quick_replies == ["12th", "Graduate", "Postgraduate", "Diploma"]
    chat.say("maine B.Com kiya hai 2020 mein")
    chat.say("lagbhag 70% aaye the")
    assert chat.state.language == "hi"
    chat.say("MBA marketing mein")
    chat.say("promotion chahiye")
    reply = chat.say("EMI chalega")
    assert reply.endswith("Kya yeh decision aap khud lenge, ya family ya employer ke saath?")
    chat.say("Khud")
    chat.say("Pata nahi")
    got = answers(chat)
    assert got["graduation_pct"][1] == 70
    assert got["fee_fit"][0] == "emi"
    assert got["decision_maker"][0] == "self"
    assert got["start_intake"][0] == "undecided"
    assert flow.QUALIFIED in chat.actions


def test_hindi_preference_from_the_start():
    chat = Chat(ports_for(), name="Amit", language="hi")
    assert "(ek AI)" in chat.open()
    assert chat.say("Messages band karo", quick=True).startswith("Theek hai. Ab aapko")


# --- the AI ------------------------------------------------------------------------------
def test_ai_reads_what_the_rules_cannot():
    ai = ScriptedAI(
        {
            "I studied commerce at Delhi University, finished in 2019": {
                "intent": "answer",
                "answers": [
                    {
                        "data_point": "highest_qualification",
                        "option_code": "graduate",
                        "text": "commerce degree",
                        "confidence": 0.9,
                    }  # fmt: skip
                ],
            }
        }
    )
    chat = Chat(ports_for(ai=ai))
    chat.open()
    chat.say("yes")
    reply = chat.say("I studied commerce at Delhi University, finished in 2019")
    assert "percentage" in reply
    found = chat.ports.saved[-1]
    assert (found.code, found.option_code, found.how) == ("highest_qualification", "graduate", "ai")
    assert found.confidence <= 0.85
    assert chat.last.detail["ai"] == "used"


def test_at_most_one_ai_call_per_message_and_none_when_rules_answer():
    ai = ScriptedAI()
    chat = Chat(ports_for(ai=ai))
    chat.open()
    chat.say("yes")  # no question asked yet: no AI
    chat.say("Graduate")  # rules: no AI
    chat.say("I did quite well in my final exams")  # unclear: one AI call
    chat.say("ok")  # too short to be worth a call
    assert ai.calls == ["I did quite well in my final exams"]


def test_ai_down_the_rules_still_work():
    ai = ScriptedAI(down=True)
    chat = Chat(ports_for(ai=ai))
    chat.open()
    chat.say("yes")
    reply = chat.say("I studied commerce at Delhi University")
    assert reply == "Sorry, I didn't quite get that. What is your highest qualification?"
    assert chat.last.detail["ai"] == "failed"
    chat.say("B.Com 2019")
    assert chat.answer("highest_qualification").option_code == "graduate"
    assert "percentage" in chat.last.replies[0].text


def test_ai_off_with_the_fake_provider():
    chat = Chat(ports_for())  # ScriptedAI(off=True): like AI_PROVIDER=fake
    chat.open()
    chat.say("yes")
    chat.say("I studied commerce at Delhi University")
    assert chat.last.detail["ai"] == "off"
    assert chat.say("Graduate").endswith("Roughly what percentage did you score in graduation?")


def test_turn_detail_explains_what_happened():
    chat = Chat(ports_for())
    chat.open()
    chat.say("yes")
    chat.say("B.Com 2019")
    detail = chat.last.detail
    assert detail["stage"] == "asking"
    assert detail["asking"] == "graduation_pct"
    assert detail["answers"][0]["data_point"] == "highest_qualification"
    assert detail["eligibility"] == "incomplete"
    assert detail["signal"] is None


def test_question_switched_off_between_messages():
    ports = ports_for()
    chat = Chat(ports)
    chat.open()
    for text in ["yes", "Graduate", "64"]:
        chat.say(text)
    assert chat.state.current == "course_clarity"
    del ports.setups["TST-MBA"].points["course_clarity"]  # an admin excluded it meanwhile
    reply = chat.say("hmm")
    assert reply.endswith("What is your main goal with this programme?")
