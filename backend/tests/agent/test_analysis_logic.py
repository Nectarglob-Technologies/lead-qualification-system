"""Step 19: the response analysis checks and the rules fallback (no database, no Azure).

Conversations are played with the real agent (tests/agent/helpers) and then analysed.
"""

from __future__ import annotations

from tests.agent.helpers import Chat, ScriptedAI, ports_for

from app.services.agent.setup import Known
from app.services.analysis import logic as L


def play(*messages, name="Rahul", **ports_kw):
    chat = Chat(ports_for(**ports_kw), name=name)
    chat.open()
    for text in messages:
        chat.say(text)
    return chat


def analysis_input(chat) -> L.AnalysisInput:
    lines = []
    for number, (who, text) in enumerate(chat.transcript, start=1):
        if text:
            lines.append(L.Line(number, "student" if who == "student" else "agent", text))
    events = [
        (a.data["kind"], bool(a.data.get("repeated"))) for a in getattr(chat, "all_actions", [])
    ]
    return L.AnalysisInput(
        lines=lines,
        setup=chat.ports.setup,
        known=dict(chat.ports.known),
        state=chat.state,
        name=chat.name,
        stopped=chat.state.closed_reason == "opted_out",
        objection_events=events,
    )


RAHUL = ("yes", "B.Com 2019, around 64%", "MBA in marketing", "Promotion", "EMI works",
         "Myself", "January", "Myself", "Yes, call me", "After 7 pm")  # fmt: skip


# --- rules fallback --------------------------------------------------------------------
def test_rahul_by_rules():
    data = analysis_input(play(*RAHUL))
    result = L.by_rules(data)
    assert result.sentiment == L.POSITIVE
    assert result.next_best_action == "call_at_preferred_time"
    assert result.summary.startswith("Rahul enquired about Online MBA.")
    assert "highest qualification: Graduate" in result.summary
    assert "Eligibility: eligible" in result.summary
    assert result.summary.endswith("The student is waiting for a counsellor.")
    assert result.method == "rules"


def test_vikram_by_rules():
    data = analysis_input(play("yes", "Graduate", "45%", name="Vikram"))
    result = L.by_rules(data)
    assert result.next_best_action == "close_not_eligible"
    assert "(Graduation 45% is below the 50% minimum)" in result.summary
    assert result.summary.endswith("The conversation is closed (not eligible).")


def test_stop_by_rules():
    data = analysis_input(play("yes", "STOP"))
    result = L.by_rules(data)
    assert (result.sentiment, result.next_best_action) == (L.OPT_OUT, "respect_opt_out")


def test_fee_objection_resolved_once_emi_is_chosen():
    chat = play("yes", "Graduate", "64", "MBA", "Promotion", "Too expensive", ai=ScriptedAI())
    data = analysis_input(chat)
    assert L.rules_objections(data) == [
        {"kind": "fees", "resolved": False, "note": None, "by": "rules"}
    ]
    assert L.by_rules(data).sentiment == L.NEGATIVE
    chat.say("EMI works")
    data = analysis_input(chat)
    assert L.rules_objections(data)[0]["resolved"] is True
    assert L.by_rules(data).sentiment == L.NEUTRAL


def test_repeated_objection_is_unresolved():
    chat = play("yes", "will I get a job after this?", ai=ScriptedAI())
    data = analysis_input(chat)
    data.objection_events = [("placement", False), ("placement", True)]
    assert L.rules_objections(data) == [
        {"kind": "placement", "resolved": False, "note": None, "by": "rules"}
    ]


def test_other_rule_actions():
    data = analysis_input(play("yes", "Graduate"))
    assert L.rules_action(data) == "no_action"
    data.known["next_step_request"] = Known("fees_or_details")
    assert L.rules_action(data) == "send_details"
    data.known["next_step_request"] = Known("none")
    data.known["start_intake"] = Known("over_12_months")
    assert L.rules_action(data) == "nurture_later"
    data.state.eligibility = {"outcome": "needs_review"}
    assert L.rules_action(data) == "eligibility_review"
    paused = analysis_input(play("Not right now"))
    assert L.rules_action(paused) == "nurture_later"


# --- checking the AI's analysis --------------------------------------------------------
def ai(**fields) -> L.AiConversationAnalysis:
    base = {
        "summary": "Rahul has a B.Com (64%) and wants the Online MBA in marketing for a "
        "promotion. He will pay through EMI and wants a call after 7 pm.",
        "sentiment": "positive",
        "objections": [],
        "answers": [],
        "next_best_action": "call_at_preferred_time",
        "key_facts": ["After 7 pm"],
    }
    base.update(fields)
    return L.AiConversationAnalysis(**base)


def test_a_good_ai_analysis_passes():
    data = analysis_input(play(*RAHUL))
    result = L.check(ai(), data)
    assert result.method == "ai"
    assert result.summary.startswith("Rahul has a B.Com (64%)")
    assert result.sentiment == L.POSITIVE
    assert result.next_best_action == "call_at_preferred_time"
    assert result.key_facts == ["After 7 pm"]
    assert result.dropped == []


def test_a_made_up_number_in_the_summary_falls_back_to_rules():
    data = analysis_input(play(*RAHUL))
    result = L.check(ai(summary="Rahul scored 72% and can pay Rs 2,00,000."), data)
    assert result.summary.startswith("Rahul enquired about Online MBA.")
    assert result.dropped[0].startswith("summary: number not in the conversation (72")


def test_opt_out_only_with_a_stop_word():
    data = analysis_input(play(*RAHUL))
    result = L.check(ai(sentiment="opt_out"), data)
    assert result.sentiment == L.NEGATIVE
    assert "opt_out without a stop word" in result.dropped[0]
    stopped = analysis_input(play("yes", "stop"))
    assert L.check(ai(sentiment="positive"), stopped).sentiment == L.OPT_OUT


def test_certain_outcomes_keep_their_action():
    stopped = analysis_input(play("yes", "stop"))
    assert L.check(ai(next_best_action="call_now"), stopped).next_best_action == "respect_opt_out"
    vikram = analysis_input(play("yes", "Graduate", "45", name="Vikram"))
    result = L.check(ai(next_best_action="call_now", summary=""), vikram)
    assert result.next_best_action == "close_not_eligible"
    assert L.check(ai(next_best_action="buy_now"), analysis_input(play(*RAHUL))).dropped


def test_key_facts_must_be_the_students_words():
    data = analysis_input(play(*RAHUL))
    result = L.check(ai(key_facts=["after 7 PM", "I am very rich", "EMI works"]), data)
    assert result.key_facts == ["after 7 PM", "EMI works"]
    assert any("not the student's words" in d for d in result.dropped)


def test_objection_types_are_checked_and_recorded_ones_kept():
    chat = play("yes", "Graduate", "64", "MBA", "Promotion", "Too expensive", ai=ScriptedAI())
    data = analysis_input(chat)
    result = L.check(
        ai(
            summary="",
            objections=[{"kind": "weather", "resolved": False}, {"kind": "time", "resolved": True}],
        ),  # fmt: skip
        data,
    )
    assert [(o["kind"], o["by"]) for o in result.objections] == [("time", "ai"), ("fees", "rules")]


def test_missed_answer_with_a_real_quote_is_kept():
    chat = play("yes", "Graduate", "64", "MBA, my company will pay for it", ai=ScriptedAI())
    data = analysis_input(chat)
    quote_id = next(line.message_id for line in data.lines if "company" in line.text)
    result = L.check(
        ai(
            answers=[
                {
                    "data_point": "funding_source",
                    "option_code": "employer",
                    "quote": "my company will pay for it",
                    "confidence": 0.95,
                }
            ]
        ),  # fmt: skip
        data,
    )
    ((found, message_id),) = result.answers
    assert (found.code, found.option_code, found.confidence) == ("funding_source", "employer", 0.85)
    assert message_id == quote_id


def test_missed_answers_are_checked():
    data = analysis_input(play(*RAHUL[:6]))
    result = L.check(
        ai(
            answers=[
                {
                    "data_point": "decision_maker",
                    "option_code": "parents",  # already answered
                    "quote": "Myself",
                    "confidence": 0.9,
                },
                {
                    "data_point": "start_intake",
                    "option_code": "within_3_months",
                    "quote": "I will join next week",
                    "confidence": 0.9,
                },  # invented quote
                {
                    "data_point": "funding_source",
                    "option_code": "rich_uncle",
                    "quote": "EMI works",
                    "confidence": 0.9,
                },  # unknown option
                {
                    "data_point": "highest_qualification",
                    "option_code": "postgraduate",
                    "quote": "B.Com",
                    "confidence": 0.9,
                },  # eligibility: never filled here
                {
                    "data_point": "funding_source",
                    "option_code": "self",
                    "quote": "EMI works",
                    "confidence": 0.4,
                },  # too unsure
            ]
        ),  # fmt: skip
        data,
    )
    assert result.answers == []
    assert len([d for d in result.dropped if d.startswith("answer ")]) == 5


def test_unconfirmed_crm_note_answers_can_be_filled():
    known = {"decision_maker": Known("parents", None, None, "crm_note")}
    chat = play("yes", "Graduate", "64", "MBA, I will decide myself", known=known)
    data = analysis_input(chat)
    assert "decision_maker" in L.open_points(data)


def test_prompt_values():
    data = analysis_input(play(*RAHUL))
    values = L.prompt_values(data, "2026-11-24")
    assert values["name"] == "Rahul" and values["programme"] == "Online MBA"
    assert "- Highest qualification: Graduate" in values["known"]
    assert values["transcript"].startswith("[1] Assistant: Hi Rahul")
    assert "call_at_preferred_time: Call at the student's preferred time" in values["actions"]
    assert values["eligibility"].startswith("eligible")


def test_transcript_keeps_the_last_messages():
    lines = [L.Line(i, "student", f"message {i}") for i in range(1, 81)]
    text = L.transcript(lines)
    assert text.startswith("(the first 20 messages are left out)")
    assert text.endswith("[80] Student: message 80")
