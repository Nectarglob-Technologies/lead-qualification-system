"""Step 17b in whole conversations: knowledge-base answers, objections, handover notes.

Fake knowledge base: a fee sheet (Rs 1,60,000, 24 months, EMI from Rs 6,700, loans) and an
FAQ (UGC-entitled, NAAC A+). The AI's answers are scripted; the real checks run on them.
"""

from __future__ import annotations

from tests.agent.helpers import Chat, ScriptedAI, ports_for

from app.services.agent import flow

FEE_ANSWER = {
    "answerable": True,
    "answer": "The Online MBA fee is Rs 1,60,000 for 24 months, with EMI from Rs 6,700 a month.",
    "used_passages": [1],
}
EMI_ANSWER = {
    "answerable": True,
    "answer": "You can pay through EMI from Rs 6,700 per month, or take an education loan "
    "through our partner banks.",
    "used_passages": [1],
}
UGC_ANSWER = {
    "answerable": True,
    "answer": "Yes, the Online MBA is UGC-entitled and the university is NAAC A+ accredited.",
    "used_passages": [1],
}


def to_fee_question(chat):
    chat.open()
    for text in ["yes", "Graduate", "64", "Online MBA", "Promotion"]:
        chat.say(text)
    assert chat.state.current == "fee_fit"


# --- answers from the knowledge base ---------------------------------------------------
def test_question_answered_then_back_to_the_question():
    ai = ScriptedAI(answers={"What is the fee for the online MBA?": FEE_ANSWER})
    chat = Chat(ports_for(ai=ai))
    chat.open()
    chat.say("yes")
    chat.say("Graduate")
    reply = chat.say("What is the fee for the online MBA?")
    assert reply == (
        "The Online MBA fee is Rs 1,60,000 for 24 months, with EMI from Rs 6,700 a month. "
        "A counsellor will confirm the latest fees. "
        "Roughly what percentage did you score in graduation?"
    )
    assert chat.last.replies[0].sources[0]["title"] == "Online MBA fee sheet 2026"
    assert chat.last.detail["knowledge"]["status"] == "answered"
    assert chat.state.answered == 1
    assert chat.state.asked["graduation_pct"] == 1  # a question is not a failed attempt
    assert chat.state.notes == []


def test_made_up_fee_is_blocked_and_noted():
    ai = ScriptedAI(
        answers={
            "What is the fee?": {
                "answerable": True,
                "answer": "The fee is Rs 1,20,000.",
                "used_passages": [1],
            }
        }
    )
    chat = Chat(ports_for(ai=ai))
    chat.open()
    chat.say("yes")
    reply = chat.say("What is the fee?")
    assert reply.startswith("Good question. I've noted it for your counsellor")
    assert "1,20,000" not in reply
    assert chat.last.detail["knowledge"]["status"] == "blocked"
    assert chat.state.notes == ["What is the fee?"]


def test_unanswerable_question_asked_twice_goes_to_a_counsellor():
    ai = ScriptedAI(answers={})  # the AI finds nothing in the passages
    ports = ports_for(ai=ai)
    chat = Chat(ports)
    chat.open()
    chat.say("yes")
    first = chat.say("Is there a hostel for MBA students?")
    assert first.startswith("Good question. I've noted it")
    assert chat.state.stage == "asking"
    second = chat.say("do you have a hostel facility for MBA students?")
    assert second.startswith("Sure, I'll ask a counsellor to contact you.")
    assert chat.state.handover["reason"] == "unanswered_question"
    note = chat.state.handover["note"]
    assert note["reason_text"].startswith("A question the knowledge base could not answer")
    assert "do you have a hostel facility for MBA students?" in note["open_questions"]


def test_question_with_no_matching_documents_is_noted():
    chat = Chat(ports_for(ai=ScriptedAI()))
    chat.open()
    chat.say("yes")
    chat.say("Do you have a cricket ground?")
    assert chat.last.detail["knowledge"]["status"] == "no_answer"
    assert chat.state.misses == ["Do you have a cricket ground?"]


def test_fake_provider_questions_are_noted_like_17a():
    chat = Chat(ports_for())  # AI off
    chat.open()
    chat.say("yes")
    reply = chat.say("What is the fee for the online MBA?")
    assert reply.startswith("Good question. I've noted it for your counsellor")
    assert chat.last.detail["knowledge"]["status"] == "off"
    assert chat.state.misses == []  # no AI: not counted as a miss


def test_ai_down_question_noted_and_chat_continues():
    chat = Chat(ports_for(ai=ScriptedAI(down=True)))
    chat.open()
    chat.say("yes")
    reply = chat.say("What is the fee for the online MBA?")
    assert reply.endswith("What is your highest qualification?")
    assert chat.last.detail["knowledge"]["status"] == "failed"
    chat.say("Graduate")
    assert chat.answer("highest_qualification").option_code == "graduate"


def test_questions_after_the_handover_are_answered_too():
    ai = ScriptedAI(answers={"What is the fee for the online MBA?": FEE_ANSWER})
    chat = Chat(ports_for(ai=ai))
    chat.open()
    chat.say("yes")
    chat.say("call me")
    chat.say("Evening")
    reply = chat.say("What is the fee for the online MBA?")
    assert reply.startswith("The Online MBA fee is Rs 1,60,000")
    assert reply.endswith("A counsellor will contact you soon.")


def test_at_most_two_ai_calls_per_message():
    ai = ScriptedAI(
        script={"hmm what about the fee for this": {"intent": "question"}},
        answers={"hmm what about the fee for this": FEE_ANSWER},
    )
    chat = Chat(ports_for(ai=ai), max_attempts=2)
    chat.open()
    chat.say("yes")
    chat.say("hmm what about the fee for this")  # reading it (AI) + the answer (AI)
    assert chat.last.detail["ai_calls"] == 2
    assert len(ai.calls) == 1 and len(ai.answer_calls) == 1


def test_answers_can_be_switched_off():
    ai = ScriptedAI(answers={"What is the fee for the online MBA?": FEE_ANSWER})
    ports = ports_for(ai=ai)
    chat = Chat(ports)
    chat.open()
    chat.say("yes")
    turn = flow.Turn(chat.state, ports.setup, ports.known, ports, today=chat_today(),
                     kb_answers=False)  # fmt: skip
    result = turn.run(flow.Incoming("What is the fee for the online MBA?"))
    assert result.replies[0].text.startswith("Good question. I've noted it")
    assert ai.answer_calls == []


def chat_today():
    from tests.agent.helpers import TODAY

    return TODAY


# --- objections ------------------------------------------------------------------------
def test_too_expensive_gets_emi_options_not_cannot_afford():
    ai = ScriptedAI(answers={"Too expensive": EMI_ANSWER})
    chat = Chat(ports_for(ai=ai))
    to_fee_question(chat)
    reply = chat.say("Too expensive", quick=True)
    assert reply.startswith("I understand, fees are a big decision. You can pay through EMI")
    assert "A counsellor will confirm the latest fees." in reply
    assert reply.endswith("Which range works for you?")  # the fee question, asked again
    assert chat.answer("fee_fit") is None  # not "cannot afford" yet
    assert flow.OBJECTION in chat.actions
    assert chat.state.objections == ["fees"]
    chat.say("EMI works", quick=True)
    assert chat.answer("fee_fit").option_code == "emi"


def test_fee_worry_again_after_the_options_means_cannot_afford():
    ai = ScriptedAI(answers={"Too expensive": EMI_ANSWER})
    chat = Chat(ports_for(ai=ai))
    to_fee_question(chat)
    chat.say("Too expensive", quick=True)
    reply = chat.say("still too expensive for me")
    assert "Thanks for being open about it. I've noted this for your counsellor." in reply
    assert chat.answer("fee_fit").option_code == "cannot_afford"
    assert chat.state.stage == "asking"  # no handover for fees: the answer is recorded


def test_cant_afford_even_with_emi_is_recorded_at_once():
    chat = Chat(ports_for(ai=ScriptedAI()))
    to_fee_question(chat)
    chat.say("I can't afford it even with EMI")
    assert chat.answer("fee_fit").option_code == "cannot_afford"


def test_recognition_question_answered_from_the_faq():
    ai = ScriptedAI(answers={"Is it UGC approved?": UGC_ANSWER})
    chat = Chat(ports_for(ai=ai))
    chat.open()
    chat.say("yes")
    reply = chat.say("Is it UGC approved?")
    assert reply.startswith("That's an important question. Yes, the Online MBA is UGC-entitled")
    assert "fees" not in reply.lower()  # no fee disclaimer on a recognition answer
    assert chat.last.replies[0].sources[0]["title"] == "Programme FAQ"


def test_objection_without_facts_offers_a_counsellor():
    chat = Chat(ports_for(ai=ScriptedAI()))  # the AI finds no answer in the passages
    chat.open()
    chat.say("yes")
    reply = chat.say("will I get a job after this?")
    assert reply.startswith(
        "I understand, a good career outcome matters. A counsellor can tell you more about this."
    )


def test_family_and_thinking_get_the_opening_only():
    chat = Chat(ports_for(ai=ScriptedAI()))
    chat.open()
    chat.say("yes")
    reply = chat.say("I need to ask my father first")
    assert reply.startswith("Of course, it's good to involve your family.")
    assert reply.endswith("What is your highest qualification?")
    assert "knowledge" not in chat.last.detail  # no search for family worries


def test_same_worry_again_goes_to_a_counsellor():
    chat = Chat(ports_for(ai=ScriptedAI()))
    chat.open()
    chat.say("yes")
    chat.say("will I get a job after this?")
    reply = chat.say("but what about placements, will I get a job?")
    assert reply.startswith("Sure, I'll ask a counsellor to contact you.")
    assert chat.state.handover["reason"] == "repeated_objection"
    assert chat.state.handover["note"]["objections"] == ["placement"]


def test_ai_spots_an_objection_the_words_miss():
    ai = ScriptedAI(
        script={
            "my salary is small, this is a lot for me": {"intent": "objection", "objection": "fees"}
        },  # fmt: skip
        answers={"my salary is small, this is a lot for me": EMI_ANSWER},
    )
    chat = Chat(ports_for(ai=ai))
    to_fee_question(chat)
    chat.say("my salary is small, this is a lot for me")
    assert chat.state.objections == ["fees"]
    assert chat.last.detail["objection"] == "fees"


def test_hinglish_fee_objection():
    chat = Chat(ports_for(ai=ScriptedAI()), language="hi")
    to_fee_question(chat)
    reply = chat.say("bahut mehenga hai")
    assert reply.startswith("Samajh sakta hoon, fees ek bada decision hai.")


# --- translation of missing Hindi question texts ----------------------------------------
def test_missing_hindi_question_is_translated_once():
    english = "Which programme and specialisation are you interested in?"
    hindi = "Aap kaun sa programme aur specialisation lena chahte hain?"
    ai = ScriptedAI(translations={english: hindi})
    chat = Chat(ports_for(ai=ai), language="hi")
    chat.open()
    chat.say("haan ji")
    chat.say("Graduate")
    reply = chat.say("64 percent aaye the")
    assert reply.endswith(hindi)
    assert chat.state.translations == {"course_clarity:hi": hindi}
    chat.say("hmm")  # not understood: asked again, from the cache
    assert chat.last.replies[0].text.endswith(hindi)
    assert ai.translate_calls == [english]


def test_translation_not_trusted_falls_back_to_english():
    english = "Which programme and specialisation are you interested in?"
    ai = ScriptedAI(translations={english: "Programme 2 kaunsa?"})  # adds a number
    chat = Chat(ports_for(ai=ai), language="hi")
    chat.open()
    chat.say("haan ji")
    chat.say("Graduate")
    assert chat.say("64 percent aaye the").endswith(english)


# --- handover note ---------------------------------------------------------------------
def test_handover_note_is_kept_up_to_date():
    chat = Chat(ports_for())
    chat.open()
    chat.say("yes")
    chat.say("Graduate")
    chat.say("what are the fees?")
    chat.say("Can I talk to a person?")
    note = chat.state.handover["note"]
    assert note["reason"] == "asked_for_person"
    assert note["answers"]["Highest qualification"] == "Graduate"
    assert note["open_questions"] == ["what are the fees?"]
    assert note["preferred_time"] is None
    handover = next(a for a in chat.last.actions if a.kind == flow.HANDOVER)
    assert handover.data["note"]["reason"] == "asked_for_person"
    chat.say("Weekend", quick=True)
    assert chat.state.handover["note"]["preferred_time"] == "Weekend"
