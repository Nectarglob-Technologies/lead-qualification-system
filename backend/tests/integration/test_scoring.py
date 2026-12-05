"""Step 20 against your real database (rolled back): lead scoring.

Uses the test programmes of the Step 17a tests. The test MBA gets its own active scoring
version (a copy of the seed's v1), so the numbers do not depend on what you activated.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

pytest.importorskip("fastapi")

from sqlalchemy import select  # noqa: E402
from tests.integration.test_analysis import RAHUL, AnalysisGateway  # noqa: E402
from tests.integration.test_conversations import (  # noqa: E402
    SETTINGS,
    audits,
    chat,
    make_lead,
    world,  # noqa: F401 - fixture
)

from app.models import (  # noqa: E402
    EngagementRule,
    OverrideRule,
    ScoreHistory,
    ScoringConfig,
)
from app.services import analysis_service, scoring_service  # noqa: E402
from app.services import conversation_service as service  # noqa: E402


@pytest.fixture
def version(db_session, world):  # noqa: F811
    """An active scoring version for the test MBA, with the seed's v1 values and rules."""
    default = scoring_service.config_for(db_session, None)
    config = ScoringConfig(
        version_label="t1", programme_code=world["mba"], status="active",
        weight_budget=Decimal("0.25"), weight_authority=Decimal("0.15"),
        weight_need=Decimal("0.35"), weight_timeline=Decimal("0.25"),
        engagement_min=-15, engagement_max=10, hot_min=75, warm_min=50, nurture_min=25,
    )  # fmt: skip
    db_session.add(config)
    db_session.flush()
    rules = {
        "fast_reply": ({"metric": "reply_minutes", "op": "lte", "value": 60}, 5),
        "negative": ({"any": [{"field": "sentiment", "op": "eq", "value": "negative"},
                              {"field": "unresolved_objection", "op": "eq", "value": True}]},
                     -10),
    }  # fmt: skip
    for code, (condition, points) in rules.items():
        db_session.add(EngagementRule(config_id=config.id, code=code, description=code,
                                      condition=condition, points=points))  # fmt: skip
    db_session.add_all(
        [
            OverrideRule(config_id=config.id, code="opt_out", description="Opted out",
                         condition={"field": "sentiment", "op": "eq", "value": "opt_out"},
                         effect="close", priority=10),
            OverrideRule(config_id=config.id, code="callback_request", description="Callback",
                         condition={"all": [
                             {"field": "eligible", "op": "eq", "value": True},
                             {"field": "next_step_request", "op": "eq",
                              "value": "callback_or_application"}]},
                         effect="min_tier", tier="hot", priority=20),
        ]
    )  # fmt: skip
    db_session.flush()
    db_session.expire(config)
    return {"config": config, "default": default}


def rows(db_session, lead):
    return list(
        db_session.scalars(
            select(ScoreHistory).where(ScoreHistory.lead_id == lead.id).order_by(ScoreHistory.id)
        )
    )


def test_conversation_scores_as_it_goes(db_session, world, version):  # noqa: F811
    lead = make_lead(db_session, world, "Scored")
    conversation = service.start(db_session, lead.id, settings=SETTINGS).conversation
    assert lead.current_score is None
    outcome = chat(db_session, conversation, *RAHUL)
    assert "score" in outcome.detail
    history = rows(db_session, lead)
    assert history, "the turns that saved answers wrote score rows"
    assert all(r.config_id == version["config"].id for r in history)
    assert {r.trigger for r in history} <= {"answer", "message"}
    finals = [r.final_score for r in history]
    assert finals == sorted(finals)  # every answer adds points
    chat(db_session, conversation, "Yes, call me")
    db_session.refresh(lead)
    assert lead.current_tier == "hot"
    last = rows(db_session, lead)[-1]
    assert lead.current_score == last.final_score
    assert last.breakdown["version"] == "t1"
    assert set(last.breakdown["dimensions"]) == {"budget", "authority", "need", "timeline"}
    assert last.reason and "BANT" in last.reason
    assert audits(db_session, "lead", lead.id, "score")


def test_unchanged_score_writes_no_row_but_manual_does(db_session, world, version):  # noqa: F811
    lead = make_lead(db_session, world, "Again")
    conversation = service.start(db_session, lead.id, settings=SETTINGS).conversation
    chat(db_session, conversation, "yes", "Graduate")
    before = len(rows(db_session, lead))
    again = scoring_service.score_lead(db_session, lead.id, trigger="message")
    assert again.saved is False and len(rows(db_session, lead)) == before
    manual = scoring_service.score_lead(db_session, lead.id, trigger="manual")
    assert manual.saved is True and len(rows(db_session, lead)) == before + 1


def test_not_eligible_is_disqualified_status_untouched(db_session, world, version):  # noqa: F811
    lead = make_lead(db_session, world, "Vikram")
    conversation = service.start(db_session, lead.id, settings=SETTINGS).conversation
    chat(db_session, conversation, "yes", "Graduate", "45%")
    db_session.refresh(lead)
    status = lead.status  # set by the agent (closed), not by scoring
    assert lead.current_tier == "disqualified"
    scoring_service.score_lead(db_session, lead.id, trigger="manual")
    assert lead.status == status


def test_stop_scores_cold(db_session, world, version):  # noqa: F811
    lead = make_lead(db_session, world, "Stopper")
    conversation = service.start(db_session, lead.id, settings=SETTINGS).conversation
    chat(db_session, conversation, "yes", "STOP")
    db_session.refresh(lead)
    assert lead.current_tier == "cold"
    outcome = scoring_service.score_lead(db_session, lead.id, trigger="manual")
    assert outcome.row.overrides_applied == ["opt_out"]


def test_negative_analysis_lowers_the_score(db_session, world, version):  # noqa: F811
    lead = make_lead(db_session, world, "Unhappy")
    conversation = service.start(db_session, lead.id, settings=SETTINGS).conversation
    chat(db_session, conversation, "yes", "B.Com 2019, around 64%", "MBA in marketing")
    scoring_service.score_lead(db_session, lead.id, trigger="manual")
    before = lead.current_score
    gateway = AnalysisGateway({"summary": "Unhappy is worried.", "sentiment": "negative",
                               "objections": [], "answers": [], "next_best_action": "nurture",
                               "key_facts": []})  # fmt: skip
    analysis_service.analyse(db_session, conversation.id, gateway=gateway)
    db_session.refresh(lead)
    assert lead.current_score < before
    assert "negative" in rows(db_session, lead)[-1].breakdown["facts"]["sentiment"]


def test_default_version_when_the_programme_has_none(db_session, world, version):  # noqa: F811
    if version["default"] is None:
        pytest.skip("no active default scoring version in this database")
    lead = make_lead(db_session, world, "Bachelor", programme="bba")
    outcome = scoring_service.score_lead(db_session, lead.id, trigger="manual")
    assert outcome.config.id == version["default"].id


def test_api(api_client, auth_headers, db_session, world, version):  # noqa: F811
    lead = make_lead(db_session, world, "ApiScored")
    conversation = service.start(db_session, lead.id, settings=SETTINGS).conversation
    chat(db_session, conversation, "yes", "Graduate")
    manager = auth_headers("manager")
    made = api_client.post(f"/api/v1/leads/{lead.id}/score", headers=manager)
    assert made.status_code == 200, made.text
    body = made.json()
    assert body["saved"] is True and body["version"] == "t1"
    assert body["row"]["trigger"] == "manual"
    assert body["breakdown"]["tier_final"] == body["current_tier"]
    history = api_client.get(f"/api/v1/leads/{lead.id}/scores", headers=manager).json()
    assert history[0]["id"] == body["row"]["id"]
    assert history[0]["version_label"] == "t1"
    listed = api_client.get(f"/api/v1/leads?q={lead.crm_lead_id}", headers=manager).json()
    assert listed["items"][0]["current_tier"] == body["current_tier"]
    assert listed["items"][0]["current_score"] == body["current_score"]
    counsellor = auth_headers("counsellor")
    assert api_client.post(f"/api/v1/leads/{lead.id}/score", headers=counsellor).status_code == 403


def test_rescore_is_for_admins(api_client, auth_headers, db_session, world, version):  # noqa: F811
    make_lead(db_session, world, "Bulk1")
    make_lead(db_session, world, "Bulk2")
    body = {"programme_code": world["mba"]}
    refused = api_client.post("/api/v1/scoring/rescore", json=body, headers=auth_headers("manager"))
    assert refused.status_code == 403
    done = api_client.post("/api/v1/scoring/rescore", json=body, headers=auth_headers("admin"))
    assert done.status_code == 200, done.text
    result = done.json()
    assert result["leads"] >= 2 and result["scored"] == result["leads"] and result["failed"] == 0


def test_console_score_now(api_client, auth_headers, db_session, world, version):  # noqa: F811
    headers = auth_headers("manager")
    created = api_client.post("/api/v1/console/test-leads",
                              json={"full_name": "Console Scored",
                                    "programme_code": world["mba"]},
                              headers=headers).json()  # fmt: skip
    assert created["scores"] == []
    lead_id = created["lead"]["id"]
    view = api_client.post(f"/api/v1/console/test-leads/{lead_id}/score", headers=headers)
    assert view.status_code == 200, view.text
    data = view.json()
    assert len(data["scores"]) == 1 and data["scores"][0]["trigger"] == "manual"
    assert data["lead"]["current_tier"] == data["scores"][0]["tier_final"]
    assert api_client.post(f"/api/v1/leads/{lead_id}/score", headers=headers).status_code == 404
