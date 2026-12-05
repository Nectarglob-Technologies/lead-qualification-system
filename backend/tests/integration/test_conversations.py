"""Step 17a against your real database (rolled back): whole conversations, saved for real.

Uses the data points, options and questions in your database (the Step 8 seed). Like the
Step 16 tests, it creates its own programmes (an MBA needing graduation with 50%, a BBA
needing 12th) and switches every other programme off inside the rolled-back transaction.
The AI is a scripted stand-in (no Azure calls).
"""

from __future__ import annotations

import random
import re
import uuid
from decimal import Decimal

import pytest

pytest.importorskip("fastapi")

from sqlalchemy import select, update  # noqa: E402

from app.ai.errors import AIError  # noqa: E402
from app.ai.types import StructuredResult, Usage  # noqa: E402
from app.core.config import get_settings  # noqa: E402
from app.core.errors import BadRequestError  # noqa: E402
from app.models import (  # noqa: E402
    AiAnalysis,
    AuditLog,
    ConsentRecord,
    DataPoint,
    EligibilityResult,
    Lead,
    Message,
    Programme,
    ProgrammeEligibilityRule,
    QualificationAnswer,
    SuppressionEntry,
)
from app.services import conversation_service as service  # noqa: E402
from app.services.agent import answers as A  # noqa: E402
from app.services.agent import understand as U  # noqa: E402

pytestmark = pytest.mark.integration
SETTINGS = get_settings()


@pytest.fixture
def world(db_session):
    tag = uuid.uuid4().hex[:6].upper()
    mba, bba = f"CNV-MBA-{tag}", f"CNV-BBA-{tag}"
    db_session.execute(update(Programme).values(is_active=False))  # rolled back afterwards
    db_session.add_all(
        [
            Programme(
                code=mba,
                name="Test Online MBA",
                university=f"Uni {tag}",
                level="pg",
                mode="online",
                aliases=["online mba"],
            ),  # fmt: skip
            Programme(
                code=bba, name="Test Online BBA", university=f"Uni {tag}", level="ug", mode="online"
            ),  # fmt: skip
        ]
    )
    db_session.flush()
    db_session.add_all(
        [
            ProgrammeEligibilityRule(
                programme_code=mba, min_qualification="graduate", min_graduation_pct=Decimal(50)
            ),
            ProgrammeEligibilityRule(programme_code=bba, min_qualification="12th"),
        ]
    )
    db_session.flush()
    return {"mba": mba, "bba": bba, "tag": tag}


def make_lead(db_session, world, name, programme="mba", **fields):
    lead = Lead(
        crm_lead_id=f"CNV-{world['tag']}-{name}",
        full_name=f"{name} Test",
        phone_e164=f"+9199{random.randint(10_000_000, 99_999_999)}",
        email=f"{name.lower()}-{world['tag'].lower()}@example.com",
        status="ready",
        programme_code=world[programme],
        **fields,
    )
    db_session.add(lead)
    db_session.flush()
    return lead


def chat(db_session, conversation, *messages, gateway=None):
    outcome = None
    for text in messages:
        outcome = service.post_message(
            db_session, conversation.id, text, settings=SETTINGS, gateway=gateway
        )
    return outcome


def current_answers(db_session, lead):
    rows = db_session.execute(
        select(DataPoint.code, QualificationAnswer)
        .join(DataPoint, DataPoint.id == QualificationAnswer.data_point_id)
        .where(QualificationAnswer.lead_id == lead.id, QualificationAnswer.is_current.is_(True))
    ).all()
    return {code: answer for code, answer in rows}


def audits(db_session, entity, entity_id, action):
    return list(
        db_session.scalars(
            select(AuditLog).where(
                AuditLog.entity == entity,
                AuditLog.entity_id == str(entity_id),
                AuditLog.action == action,
            )
        )
    )


def reply_text(outcome):
    return " | ".join(m.content for m in outcome.replies)


class ScriptedGateway:
    """generate_structured() answers from a script; fail=True raises like an outage."""

    def __init__(self, script=None, fail=False):
        self.script = script or {}
        self.fail = fail
        self.calls = 0

    def generate_structured(self, schema, prompt, **kwargs):
        self.calls += 1
        if self.fail:
            raise AIError("unavailable", "scripted outage")
        message = prompt.rsplit("Student message:\n", 1)[1].strip()
        data = schema(**self.script.get(message, {}))
        return StructuredResult(data, "{}", Usage("fake", "scripted", 10, 5), kwargs["prompt_ref"])


# ---------------------------------------------------------------------------------------
def test_rahul_full_conversation_is_saved(db_session, world):
    rahul = make_lead(db_session, world, "Rahul")
    started = service.start(db_session, rahul.id, settings=SETTINGS)
    assert started.created
    assert "(an AI)" in started.replies[0].content
    assert "Test Online MBA" in started.replies[0].content
    assert rahul.status == "in_outreach"

    outcome = chat(db_session, started.conversation, "Yes, still interested", "B.Com 2019",
                   "around 64%")  # fmt: skip
    assert rahul.status == "engaged"
    answers = current_answers(db_session, rahul)
    assert answers["highest_qualification"].source == "conversation"
    assert answers["highest_qualification"].value_text == "B.Com"
    assert answers["graduation_pct"].value_number == Decimal("64.0")
    assert answers["graduation_pct"].source_message_id == outcome.inbound.id
    result = db_session.scalar(
        select(EligibilityResult).where(
            EligibilityResult.lead_id == rahul.id, EligibilityResult.programme_code == world["mba"]
        )
    )
    assert result.status == "eligible"

    outcome = chat(db_session, started.conversation, "MBA in marketing", "Promotion",
                   "EMI works", "Myself", "January")  # fmt: skip
    assert rahul.status == "qualified"
    changes = audits(db_session, "lead", rahul.id, "status")
    assert {(c.after["status"], c.actor_type) for c in changes} >= {("qualified", "agent")}
    outcome = chat(db_session, started.conversation, "Myself", "Yes, call me", "After 7 pm")
    assert "counsellor will contact you" in reply_text(outcome)
    assert audits(db_session, "conversation", started.conversation.id, "handover_requested")

    state = started.conversation.agent_state
    assert state["stage"] == "handover" and state["qualified"] is True
    messages = service.messages_of(db_session, started.conversation.id)
    assert len(messages) == 1 + 2 * 11  # opening + 11 student messages, each answered
    assert messages[1].payload["understood"]["signal"] is None
    assert rahul.last_inbound_at is not None and rahul.last_two_way_at is not None


def test_start_twice_returns_the_open_conversation(db_session, world):
    lead = make_lead(db_session, world, "Twice")
    first = service.start(db_session, lead.id, settings=SETTINGS)
    second = service.start(db_session, lead.id, settings=SETTINGS)
    assert not second.created and second.conversation.id == first.conversation.id
    assert len(service.messages_of(db_session, first.conversation.id)) == 1


def test_changed_answer_keeps_the_old_one_as_history(db_session, world):
    lead = make_lead(db_session, world, "Changer")
    conversation = service.start(db_session, lead.id, settings=SETTINGS).conversation
    chat(db_session, conversation, "yes", "Graduate", "60%", "MBA", "Promotion", "EMI works")
    chat(db_session, conversation, "Myself", "July")
    point = db_session.scalar(select(DataPoint).where(DataPoint.code == "graduation_pct"))
    chat(db_session, conversation, "Sorry, I got 66%")  # volunteered later
    rows = list(
        db_session.scalars(
            select(QualificationAnswer)
            .where(
                QualificationAnswer.lead_id == lead.id,
                QualificationAnswer.data_point_id == point.id,
            )  # fmt: skip
            .order_by(QualificationAnswer.id)
        )
    )
    assert [(float(r.value_number), r.is_current) for r in rows] == [(60, False), (66, True)]


def test_sneha_rerouted_after_yes(db_session, world):
    sneha = make_lead(db_session, world, "Sneha")
    conversation = service.start(db_session, sneha.id, settings=SETTINGS).conversation
    outcome = chat(db_session, conversation, "yes", "12th")
    assert "Test Online BBA would fit well" in reply_text(outcome)
    assert sneha.programme_code == world["mba"]  # not before she says yes
    outcome = chat(db_session, conversation, "Yes")
    assert sneha.programme_code == world["bba"]
    assert reply_text(outcome).startswith("Great, let's look at the Test Online BBA.")
    (switch,) = audits(db_session, "lead", sneha.id, "reroute")
    assert switch.actor_type == "agent"
    assert switch.before == {"programme_code": world["mba"]}


def test_vikram_closed_kindly(db_session, world):
    vikram = make_lead(db_session, world, "Vikram")
    conversation = service.start(db_session, vikram.id, settings=SETTINGS).conversation
    outcome = chat(db_session, conversation, "yes", "Graduate", "45%")
    assert "Graduation 45% is below the 50% minimum" in reply_text(outcome)
    assert conversation.status == "closed"
    assert vikram.status == "engaged"  # marked Disqualified by scoring (Step 20)
    assert conversation.agent_state["closed_reason"] == "not_eligible"


def test_stop_opts_out_everywhere(db_session, world):
    lead = make_lead(db_session, world, "Stopper")
    conversation = service.start(db_session, lead.id, settings=SETTINGS).conversation
    outcome = chat(db_session, conversation, "yes", "STOP")
    assert reply_text(outcome).startswith("Done. You won't get any more messages")
    assert lead.do_not_contact is True
    assert lead.status == "closed" and lead.close_reason == "opted_out"
    assert conversation.status == "closed"
    reasons = set(
        db_session.scalars(
            select(SuppressionEntry.reason).where(SuppressionEntry.phone_e164 == lead.phone_e164)
        )
    )
    assert reasons == {"opted_out"}
    consent = db_session.scalar(select(ConsentRecord).where(ConsentRecord.lead_id == lead.id))
    assert (consent.channel, consent.status, consent.source) == ("all", "withdrawn",
                                                                 "stop_keyword")  # fmt: skip
    assert consent.evidence["message_id"] == outcome.inbound.id
    assert chat(db_session, conversation, "hello?").replies == []  # never messaged again
    with pytest.raises(BadRequestError):
        service.start(db_session, lead.id, settings=SETTINGS)


def test_wrong_number(db_session, world):
    lead = make_lead(db_session, world, "Wrong")
    conversation = service.start(db_session, lead.id, settings=SETTINGS).conversation
    chat(db_session, conversation, "wrong number")
    assert lead.status == "closed" and lead.close_reason == "wrong_number"
    entry = db_session.scalar(
        select(SuppressionEntry).where(SuppressionEntry.phone_e164 == lead.phone_e164)
    )
    assert entry.reason == "wrong_number"
    assert lead.do_not_contact is False  # the email may still be right


def test_not_right_now_sets_nurture(db_session, world):
    lead = make_lead(db_session, world, "Later")
    conversation = service.start(db_session, lead.id, settings=SETTINGS).conversation
    chat(db_session, conversation, "Not right now")
    assert lead.status == "nurture"
    chat(db_session, conversation, "ok I'm free now")
    assert lead.status == "engaged"


def test_crm_note_answer_rejected_is_no_longer_current(db_session, world):
    lead = make_lead(db_session, world, "Noted")
    point = db_session.scalar(select(DataPoint).where(DataPoint.code == "highest_qualification"))
    option = next(o for o in point.answer_options if o.code == "12th")
    db_session.add(
        QualificationAnswer(
            lead_id=lead.id,
            data_point_id=point.id,
            answer_option_id=option.id,
            source="crm_note",
            confidence=Decimal("0.7"),
        )  # fmt: skip
    )
    db_session.flush()
    conversation = service.start(db_session, lead.id, settings=SETTINGS).conversation
    outcome = chat(db_session, conversation, "yes")
    assert "Our notes say: Highest qualification: 12th pass" in reply_text(outcome)
    outcome = chat(db_session, conversation, "No")
    assert "Thanks for correcting me" in reply_text(outcome)
    assert "highest_qualification" not in current_answers(db_session, lead)
    chat(db_session, conversation, "Graduate")
    assert current_answers(db_session, lead)["highest_qualification"].source == "conversation"


def test_ai_reads_an_unclear_answer_and_is_recorded(db_session, world):
    message = "I studied commerce at Delhi University, finished in 2019"
    gateway = ScriptedGateway(
        {
            message: {
                "intent": "answer",
                "answers": [
                    {
                        "data_point": "highest_qualification",
                        "option_code": "graduate",
                        "text": "commerce degree",
                        "confidence": 0.9,
                    }
                ],  # fmt: skip
            }
        }
    )
    lead = make_lead(db_session, world, "Aided")
    conversation = service.start(db_session, lead.id, settings=SETTINGS).conversation
    outcome = chat(db_session, conversation, "yes", message, gateway=gateway)
    assert gateway.calls == 1
    assert "percentage" in reply_text(outcome)
    answer = current_answers(db_session, lead)["highest_qualification"]
    assert answer.confidence == Decimal("0.850")  # AI answers are capped
    analysis = db_session.scalar(select(AiAnalysis).where(AiAnalysis.lead_id == lead.id))
    assert analysis.conversation_id == conversation.id
    assert analysis.extracted["prompt"] == "conversation_understand@2"
    assert analysis.extracted["message_id"] == outcome.inbound.id


def test_ai_outage_the_agent_asks_again(db_session, world):
    lead = make_lead(db_session, world, "Outage")
    conversation = service.start(db_session, lead.id, settings=SETTINGS).conversation
    outcome = chat(db_session, conversation, "yes", "I studied commerce at Delhi University",
                   gateway=ScriptedGateway(fail=True))  # fmt: skip
    assert reply_text(outcome).startswith("Sorry, I didn't quite get that.")
    assert outcome.detail["ai"] == "failed"
    assert db_session.scalar(select(AiAnalysis).where(AiAnalysis.lead_id == lead.id)) is None


def test_leads_that_cannot_be_contacted(db_session, world):
    blocked = make_lead(db_session, world, "Blocked", do_not_contact=True)
    with pytest.raises(BadRequestError):
        service.start(db_session, blocked.id, settings=SETTINGS)
    listed = make_lead(db_session, world, "Listed")
    db_session.add(SuppressionEntry(phone_e164=listed.phone_e164, reason="complaint"))
    db_session.flush()
    with pytest.raises(BadRequestError, match="suppression list"):
        service.start(db_session, listed.id, settings=SETTINGS)


def test_the_understood_part_is_kept_with_the_message(db_session, world):
    lead = make_lead(db_session, world, "Kept")
    conversation = service.start(db_session, lead.id, settings=SETTINGS).conversation
    outcome = chat(db_session, conversation, "yes", "B.Com 2019")
    saved = db_session.get(Message, outcome.inbound.id)
    understood = saved.payload["understood"]
    assert understood["answers"][0]["data_point"] == "highest_qualification"
    assert understood["asking"] == "graduation_pct"
    assert U.Understanding  # module import used by the AI tests above


# --- API ---------------------------------------------------------------------------------
def test_through_the_api(api_client, auth_headers, db_session, world):
    lead = make_lead(db_session, world, "Api")
    headers = auth_headers("manager")
    response = api_client.post("/api/v1/conversations", json={"lead_id": str(lead.id)},
                               headers=headers)  # fmt: skip
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["created"] is True and body["lead"]["status"] == "in_outreach"
    assert body["messages"][0]["quick_replies"] == [
        "Yes, still interested",
        "Not right now",
        "Stop messages",
    ]
    conversation_id = body["id"]
    again = api_client.post("/api/v1/conversations", json={"lead_id": str(lead.id)},
                            headers=headers)  # fmt: skip
    assert again.status_code == 200 and again.json()["created"] is False

    url = f"/api/v1/conversations/{conversation_id}/messages"
    turn = api_client.post(url, json={"quick_reply": "Yes, still interested"}, headers=headers)
    assert turn.status_code == 200, turn.text
    turn = api_client.post(url, json={"text": "B.Com 2019, around 64%"}, headers=headers).json()
    assert turn["detail"]["answers"][0]["data_point"] == "highest_qualification"
    assert turn["replies"][0]["content"].endswith("interested in?")
    assert turn["conversation"]["lead"]["status"] == "engaged"

    shown = api_client.get(f"/api/v1/conversations/{conversation_id}", headers=headers).json()
    assert len(shown["messages"]) == 5
    assert shown["messages"][1]["content_type"] == "button"
    assert shown["messages"][3]["understood"]["answers"]
    assert shown["state"]["current"] == "course_clarity"

    counsellor = auth_headers("counsellor")
    assert api_client.get(f"/api/v1/conversations/{conversation_id}",
                          headers=counsellor).status_code == 403  # fmt: skip
    assert api_client.post(url, json={}, headers=headers).status_code == 422
    assert api_client.get("/api/v1/conversations/999999999", headers=headers).status_code == 404
    missing = api_client.post("/api/v1/conversations", json={"lead_id": str(uuid.uuid4())},
                              headers=headers)  # fmt: skip
    assert missing.status_code == 404


# --- Step 17b: answers from the knowledge base, objections, handover note ----------------
class KbGateway(ScriptedGateway):
    """The offline embedding model for search, scripted AI answers. answers: student message
    -> (answer text, title of the passage it uses)."""

    def __init__(self, fake, answers):
        super().__init__()
        self.fake = fake
        self.embed_provider = fake.embed_provider
        self.answers = answers

    def embed(self, texts, *, purpose="general"):
        return self.fake.embed(texts, purpose=purpose)

    def generate_structured(self, schema, prompt, **kwargs):
        if schema is not A.AiAnswerOut:
            return super().generate_structured(schema, prompt, **kwargs)
        self.calls += 1
        message = prompt.split("The student wrote:\n", 1)[1].split("\n\nPassages", 1)[0].strip()
        text, title = self.answers.get(message, ("", ""))
        numbers = [int(n) for n, t in re.findall(r"^\[(\d+)\] (.+)$", prompt, re.M)
                   if title and t.startswith(title)]  # fmt: skip
        data = A.AiAnswerOut(answerable=bool(numbers), answer=text, used_passages=numbers[:1])
        return StructuredResult(data, "{}", Usage("fake", "scripted", 20, 10), kwargs["prompt_ref"])


@pytest.fixture
def kb(db_session, world, tmp_path):
    from app.ai.gateway import build_gateway
    from app.services import kb_service

    settings = SETTINGS.model_copy(
        update={
            "kb_upload_dir": str(tmp_path / "kb"),
            "ai_provider": "fake",
            "ai_daily_budget_inr": None,
        }  # fmt: skip
    )
    fake = build_gateway(settings)
    title = f"CNV fee sheet {world['tag']}"
    kb_service.add_manual(
        db_session,
        "Test Online MBA total fee: Rs 1,60,000 for 24 months. EMI from Rs 6,700 per month. "
        "Education loans are available through partner banks.",
        title=title,
        gateway=fake,
        settings=settings,
        programme_code=world["mba"],
    )
    db_session.flush()
    return {"fake": fake, "title": title}


def test_question_answered_from_the_knowledge_base(db_session, world, kb):
    question = "What is the fee for the test online MBA?"
    answer = "The Test Online MBA fee is Rs 1,60,000 for 24 months, with EMI from Rs 6,700."
    gateway = KbGateway(kb["fake"], {question: (answer, kb["title"])})
    lead = make_lead(db_session, world, "Asker")
    conversation = service.start(db_session, lead.id, settings=SETTINGS).conversation
    outcome = chat(db_session, conversation, "yes", question, gateway=gateway)
    text = reply_text(outcome)
    assert text.startswith(answer + " A counsellor will confirm the latest fees.")
    assert text.endswith("What is your highest qualification?")
    sources = outcome.replies[0].payload["sources"]
    assert sources[0]["title"] == kb["title"]
    row = db_session.scalar(
        select(AiAnalysis).where(
            AiAnalysis.lead_id == lead.id,
            AiAnalysis.extracted["source"].astext == "conversation_answer",
        )
    )
    assert row.extracted["status"] == "answered"
    assert row.extracted["message_id"] == outcome.inbound.id


def test_made_up_number_never_reaches_the_student(db_session, world, kb):
    question = "What is the fee for the test online MBA?"
    gateway = KbGateway(kb["fake"], {question: ("The fee is Rs 99,000.", kb["title"])})
    lead = make_lead(db_session, world, "Blocked")
    conversation = service.start(db_session, lead.id, settings=SETTINGS).conversation
    outcome = chat(db_session, conversation, "yes", question, gateway=gateway)
    assert "99,000" not in reply_text(outcome)
    assert outcome.detail["knowledge"]["status"] == "blocked"
    assert conversation.agent_state["notes"] == [question]


def test_fee_objection_shares_emi_and_is_recorded(db_session, world, kb):
    emi = "You can pay through EMI from Rs 6,700 per month, or take an education loan."
    gateway = KbGateway(kb["fake"], {"Too expensive": (emi, kb["title"])})
    lead = make_lead(db_session, world, "Worried")
    conversation = service.start(db_session, lead.id, settings=SETTINGS).conversation
    chat(db_session, conversation, "yes", "Graduate", "64", "MBA", "Promotion")
    outcome = service.post_message(
        db_session, conversation.id, None, quick_reply="Too expensive", settings=SETTINGS,
        gateway=gateway,
    )  # fmt: skip
    assert reply_text(outcome).startswith("I understand, fees are a big decision. " + emi)
    assert "fee_fit" not in current_answers(db_session, lead)
    row = db_session.scalar(
        select(AiAnalysis).where(
            AiAnalysis.lead_id == lead.id,
            AiAnalysis.extracted["source"].astext == "conversation_objection",
        )
    )
    assert row.objections[0]["kind"] == "fees" and row.objections[0]["repeated"] is False
    chat(db_session, conversation, "still too expensive for me", gateway=gateway)
    assert current_answers(db_session, lead)["fee_fit"].answer_option.code == "cannot_afford"


def test_handover_note_is_audited(db_session, world):
    lead = make_lead(db_session, world, "Noter")
    conversation = service.start(db_session, lead.id, settings=SETTINGS).conversation
    chat(db_session, conversation, "yes", "Graduate", "what are the fees?",
         "Can I talk to a person?")  # fmt: skip
    (row,) = audits(db_session, "conversation", conversation.id, "handover_requested")
    note = row.after["note"]
    assert note["reason"] == "asked_for_person"
    assert note["answers"]["Highest qualification"] == "Graduate"
    assert note["open_questions"] == ["what are the fees?"]
