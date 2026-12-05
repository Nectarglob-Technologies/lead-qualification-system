"""Step 16 against your real database (rolled back): the walkthrough students as leads.

The test creates its own programmes (an MBA needing graduation with 50%, final-year students
allowed, and a BBA needing 12th, same university) and switches every other programme off
inside the rolled-back transaction, so your own programmes never change the results.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

import pytest

pytest.importorskip("fastapi")

from sqlalchemy import select, update  # noqa: E402

from app.models import (  # noqa: E402
    AnswerOption,
    DataPoint,
    EligibilityResult,
    Lead,
    Programme,
    ProgrammeEligibilityRule,
    QualificationAnswer,
)
from app.services import eligibility_service as service  # noqa: E402

pytestmark = pytest.mark.integration


@pytest.fixture
def world(db_session):
    tag = uuid.uuid4().hex[:6].upper()
    mba, bba = f"ELT-MBA-{tag}", f"ELT-BBA-{tag}"
    db_session.execute(update(Programme).values(is_active=False))  # rolled back afterwards
    db_session.add_all(
        [
            Programme(
                code=mba, name="Test Online MBA", university=f"Uni {tag}", level="pg", mode="online"
            ),
            Programme(
                code=bba, name="Test Online BBA", university=f"Uni {tag}", level="ug", mode="online"
            ),
        ]
    )
    db_session.flush()
    db_session.add_all(
        [
            ProgrammeEligibilityRule(
                programme_code=mba,
                min_qualification="graduate",
                min_graduation_pct=Decimal(50),
                other_rules={"final_year_allowed": True},
            ),
            ProgrammeEligibilityRule(programme_code=bba, min_qualification="12th", min_age=17),
        ]
    )
    db_session.flush()
    return {"mba": mba, "bba": bba, "tag": tag}


def make_lead(
    db_session,
    world,
    name,
    qualification=None,
    pct=None,
    source="conversation",
    text=None,
    programme="mba",
):
    lead = Lead(
        crm_lead_id=f"ELT-{world['tag']}-{name}",
        full_name=name,
        status="ready",
        programme_code=world[programme],
    )
    db_session.add(lead)
    db_session.flush()
    points = {dp.code: dp for dp in db_session.scalars(select(DataPoint))}
    if qualification:
        option = db_session.scalar(
            select(AnswerOption).where(
                AnswerOption.data_point_id == points["highest_qualification"].id,
                AnswerOption.code == qualification,
            )
        )
        db_session.add(
            QualificationAnswer(
                lead_id=lead.id,
                data_point_id=points["highest_qualification"].id,
                answer_option_id=option.id,
                value_text=text,
                source=source,
                confidence=Decimal("0.9"),
            )
        )
    if pct is not None:
        db_session.add(
            QualificationAnswer(
                lead_id=lead.id,
                data_point_id=points["graduation_pct"].id,
                value_number=Decimal(str(pct)),
                source=source,
                confidence=Decimal("0.9"),
            )
        )
    db_session.flush()
    return lead


def results(db_session, lead):
    return {r.programme_code: r for r in service.current_results(db_session, lead.id)}


def test_rahul_eligible_and_saved(db_session, world):
    rahul = make_lead(db_session, world, "Rahul", "graduate", 64)
    check = service.check_lead(db_session, rahul.id)
    assert check.outcome == "eligible" and check.route_to == world["mba"]
    saved = results(db_session, rahul)[world["mba"]]
    assert saved.status == "eligible" and saved.checked_by == "rules_engine"
    assert any(r["rule"] == "graduation_pct" and r["outcome"] == "pass" for r in saved.reasons)


def test_vikram_not_eligible_anywhere(db_session, world):
    vikram = make_lead(db_session, world, "Vikram", "graduate", 45)
    check = service.check_lead(db_session, vikram.id)
    assert check.outcome == "not_eligible" and check.route_to is None
    assert check.alternatives == []  # the BBA is not offered to a graduate
    assert results(db_session, vikram)[world["mba"]].status == "not_eligible"


def test_sneha_rerouted_to_bba_without_changing_the_lead(db_session, world):
    sneha = make_lead(db_session, world, "Sneha", "12th")
    check = service.check_lead(db_session, sneha.id)
    assert check.outcome == "rerouted" and check.route_to == world["bba"]
    assert check.alternatives[0].decision.unverified == ["age"]
    stored = results(db_session, sneha)
    assert stored[world["mba"]].status == "not_eligible"
    assert stored[world["bba"]].status == "eligible"
    db_session.refresh(sneha)
    assert sneha.programme_code == world["mba"]  # only suggested; the agent confirms (Step 17)


def test_missing_answers_are_not_stored(db_session, world):
    lead = make_lead(db_session, world, "Unknown")
    check = service.check_lead(db_session, lead.id)
    assert check.outcome == "incomplete" and check.enquired.decision.missing == [
        "highest_qualification"
    ]
    assert check.saved == 0 and results(db_session, lead) == {}


def test_crm_note_answer_needs_review(db_session, world):
    lead = make_lead(db_session, world, "Noted", "graduate", 40, source="crm_note")
    check = service.check_lead(db_session, lead.id)
    assert check.outcome == "needs_review"
    assert check.profile.unconfirmed == {"qualification", "graduation_pct"}


def test_final_year_text_is_understood(db_session, world):
    lead = make_lead(db_session, world, "Final", "12th", 58, text="B.Com final year")
    check = service.check_lead(db_session, lead.id)
    assert check.profile.final_year and check.enquired.decision.status == "needs_review"


def test_same_result_is_not_stored_twice(db_session, world):
    rahul = make_lead(db_session, world, "Rahul2", "graduate", 64)
    assert service.check_lead(db_session, rahul.id).saved == 1
    assert service.check_lead(db_session, rahul.id).saved == 0
    count = len(
        list(
            db_session.scalars(
                select(EligibilityResult).where(EligibilityResult.lead_id == rahul.id)
            )
        )
    )
    assert count == 1


def test_counsellor_decision_is_kept(db_session, world, make_staff):
    lead = make_lead(db_session, world, "Cgpa", "graduate", 7.8)
    assert service.check_lead(db_session, lead.id).outcome == "needs_review"
    counsellor = make_staff("counsellor")
    service.review(
        db_session, lead.id, world["mba"], "eligible", "CGPA 7.8 = 74%", actor=counsellor
    )
    again = service.check_lead(db_session, lead.id)
    assert again.enquired.counsellor_decision is not None and again.outcome == "eligible"
    current = results(db_session, lead)[world["mba"]]
    assert current.checked_by == "counsellor" and current.reasons[0]["note"] == "CGPA 7.8 = 74%"


def test_rule_change_and_recheck(db_session, world):
    vikram = make_lead(db_session, world, "Vikram2", "graduate", 45)
    service.check_lead(db_session, vikram.id)
    rule = db_session.scalar(
        select(ProgrammeEligibilityRule).where(
            ProgrammeEligibilityRule.programme_code == world["mba"]
        )
    )
    rule.min_graduation_pct = Decimal(45)  # the rule is changed (as through the API)
    db_session.flush()
    summary = service.recheck_programme(db_session, world["mba"])
    assert summary["leads"] >= 1 and summary["changed"] >= 1
    assert results(db_session, vikram)[world["mba"]].status == "eligible"
    history = list(
        db_session.scalars(select(EligibilityResult).where(EligibilityResult.lead_id == vikram.id))
    )
    assert sorted(r.status for r in history) == ["eligible", "not_eligible"]  # history kept


def test_what_if_saves_nothing(db_session, world):
    from app.services.eligibility import Profile

    before = db_session.scalar(select(EligibilityResult.id).order_by(EligibilityResult.id.desc()))
    decisions, alternatives = service.what_if(db_session, Profile("12th"), world["mba"])
    assert decisions[0].decision.status == "not_eligible"
    assert [a.programme.code for a in alternatives] == [world["bba"]]
    after = db_session.scalar(select(EligibilityResult.id).order_by(EligibilityResult.id.desc()))
    assert before == after


def test_through_the_api(api_client, auth_headers, db_session, world):
    sneha = make_lead(db_session, world, "SnehaApi", "12th")
    headers = auth_headers("counsellor")
    response = api_client.post(
        f"/api/v1/leads/{sneha.id}/eligibility/check", json={}, headers=headers
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["outcome"] == "rerouted" and body["route_to"] == world["bba"]
    assert body["enquired"]["summary"] == "12th pass is below Graduate"
    current = api_client.get(f"/api/v1/leads/{sneha.id}/eligibility", headers=headers).json()
    assert {r["programme_code"]: r["status"] for r in current} == {
        world["mba"]: "not_eligible",
        world["bba"]: "eligible",
    }
