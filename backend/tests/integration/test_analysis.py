"""Step 19 against your real database (rolled back): response analysis.

Uses the programmes and leads of the Step 17a tests (an MBA needing graduation with 50%,
a BBA needing 12th). The AI is a scripted stand-in (no Azure calls).
"""

from __future__ import annotations

import pytest

pytest.importorskip("fastapi")

from sqlalchemy import select  # noqa: E402
from tests.integration.test_conversations import (  # noqa: E402
    SETTINGS,
    audits,
    chat,
    make_lead,
    world,  # noqa: F401 - fixture
)

from app.ai.errors import AIError  # noqa: E402
from app.ai.types import StructuredResult, Usage  # noqa: E402
from app.models import AiAnalysis, DataPoint, Message, QualificationAnswer  # noqa: E402
from app.services import analysis_service  # noqa: E402
from app.services import conversation_service as service  # noqa: E402
from app.services.analysis import logic as L  # noqa: E402

RAHUL = ("yes", "B.Com 2019, around 64%", "MBA in marketing, my company will pay for it",
         "Promotion", "EMI works", "Myself", "January")  # fmt: skip


class AnalysisGateway:
    """Returns a prepared analysis; fail=True raises like an outage."""

    def __init__(self, analysis: dict | None = None, fail: bool = False):
        self.analysis = analysis or {}
        self.fail = fail
        self.calls = 0

    def generate_structured(self, schema, prompt, **kwargs):
        assert schema is L.AiConversationAnalysis
        self.calls += 1
        if self.fail:
            raise AIError("unavailable", "scripted outage")
        return StructuredResult(
            schema(**self.analysis), "{}", Usage("fake", "scripted", 300, 120),
            kwargs["prompt_ref"],
        )  # fmt: skip


def analyses(db_session, conversation):
    return list(
        db_session.scalars(
            select(AiAnalysis)
            .where(
                AiAnalysis.conversation_id == conversation.id,
                AiAnalysis.extracted["source"].astext == "conversation_analysis",
            )
            .order_by(AiAnalysis.id)
        )
    )


def test_analysis_runs_at_the_handover(db_session, world):  # noqa: F811
    lead = make_lead(db_session, world, "Analysed")
    conversation = service.start(db_session, lead.id, settings=SETTINGS).conversation
    chat(db_session, conversation, *RAHUL)
    assert analyses(db_session, conversation) == []  # not after every message
    outcome = chat(db_session, conversation, "Yes, call me")
    assert outcome.detail["analysis"]["method"] == "rules"  # AI off
    (row,) = analyses(db_session, conversation)
    assert row.extracted["trigger"] == "milestone"
    assert row.model == "rules"
    assert row.sentiment == "positive"
    assert row.next_best_action == "call_now"
    assert row.summary.startswith("Analysed enquired about Test Online MBA.")
    note = conversation.agent_state["handover"]["note"]
    assert note["summary"] == row.summary
    assert note["next_best_action"] == "call_now"
    assert audits(db_session, "conversation", conversation.id, "analyse")


def test_stop_is_analysed_as_opt_out(db_session, world):  # noqa: F811
    lead = make_lead(db_session, world, "Stopped")
    conversation = service.start(db_session, lead.id, settings=SETTINGS).conversation
    chat(db_session, conversation, "yes", "STOP")
    (row,) = analyses(db_session, conversation)
    assert (row.sentiment, row.next_best_action) == ("opt_out", "respect_opt_out")


def test_ai_analysis_fills_a_missed_answer_with_its_quote(db_session, world):  # noqa: F811
    lead = make_lead(db_session, world, "Funded")
    conversation = service.start(db_session, lead.id, settings=SETTINGS).conversation
    chat(db_session, conversation, *RAHUL)
    gateway = AnalysisGateway(
        {
            "summary": "Funded has a B.Com with 64% and wants the MBA in marketing for a "
            "promotion; the company will pay, through EMI.",
            "sentiment": "positive",
            "objections": [],
            "answers": [
                {"data_point": "funding_source", "option_code": "employer",
                 "quote": "my company will pay for it", "confidence": 0.95},
                {"data_point": "fee_fit", "option_code": "loan",  # answered already
                 "quote": "EMI works", "confidence": 0.9},
            ],
            "next_best_action": "call_now",
            "key_facts": ["my company will pay for it", "I was promised a discount"],
        }
    )  # fmt: skip
    row = analysis_service.analyse(db_session, conversation.id, gateway=gateway)
    assert row.extracted["method"] == "ai" and row.model == "scripted"
    assert row.extracted["prompt"] == "conversation_analysis@1"
    assert row.tokens_in == 300
    assert row.extracted["key_facts"] == ["my company will pay for it"]
    assert [a["data_point"] for a in row.extracted["answers_saved"]] == ["funding_source"]
    point = db_session.scalar(select(DataPoint).where(DataPoint.code == "funding_source"))
    answer = db_session.scalar(
        select(QualificationAnswer).where(
            QualificationAnswer.lead_id == lead.id,
            QualificationAnswer.data_point_id == point.id,
            QualificationAnswer.is_current.is_(True),
        )
    )
    assert answer.answer_option.code == "employer"
    assert answer.source == "conversation" and float(answer.confidence) == 0.85
    quoted = db_session.get(Message, answer.source_message_id)
    assert "my company will pay" in quoted.content
    current = db_session.scalars(
        select(QualificationAnswer).where(QualificationAnswer.lead_id == lead.id,
                                          QualificationAnswer.is_current.is_(True))
    ).all()  # fmt: skip
    assert len(current) == len({a.data_point_id for a in current})  # one current answer each
    assert any("not an open question" in d for d in row.extracted["dropped"])


def test_ai_outage_falls_back_to_rules(db_session, world):  # noqa: F811
    lead = make_lead(db_session, world, "Outage")
    conversation = service.start(db_session, lead.id, settings=SETTINGS).conversation
    chat(db_session, conversation, "yes", "Graduate")
    row = analysis_service.analyse(db_session, conversation.id,
                                   gateway=AnalysisGateway(fail=True))  # fmt: skip
    assert row.extracted["method"] == "rules"
    assert row.extracted["ai"] == "failed: unavailable"
    assert row.summary.startswith("Outage enquired about")


def test_through_the_api(api_client, auth_headers, db_session, world):  # noqa: F811
    lead = make_lead(db_session, world, "ApiAnalysed")
    conversation = service.start(db_session, lead.id, settings=SETTINGS).conversation
    chat(db_session, conversation, "yes", "Graduate")
    headers = auth_headers("manager")
    url = f"/api/v1/conversations/{conversation.id}"
    assert api_client.get(f"{url}/analysis", headers=headers).status_code == 404
    made = api_client.post(f"{url}/analyse", headers=headers)
    assert made.status_code == 200, made.text
    body = made.json()
    assert body["method"] == "rules" and body["trigger"] == "manual"
    assert body["next_best_action_label"] == "No action needed yet"
    assert api_client.get(f"{url}/analysis", headers=headers).json()["id"] == body["id"]
    assert api_client.post(f"{url}/analyse", headers=auth_headers("counsellor")).status_code == 403


def test_console_analyse_now(api_client, auth_headers, db_session, world):  # noqa: F811
    headers = auth_headers("manager")
    created = api_client.post("/api/v1/console/test-leads",
                              json={"full_name": "Console Analysed",
                                    "programme_code": world["mba"]},
                              headers=headers).json()  # fmt: skip
    assert created["analysis"] is None and created["analyses"] == 0
    lead_id = created["lead"]["id"]
    view = api_client.post(f"/api/v1/console/test-leads/{lead_id}/analyse", headers=headers)
    assert view.status_code == 200, view.text
    assert view.json()["analysis"]["method"] == "rules"
    assert view.json()["analyses"] == 1
