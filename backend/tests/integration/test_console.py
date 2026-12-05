"""Step 18 against your real database (rolled back): test copies, reset, the console view.

Creates its own programmes (an MBA needing graduation with 50%, a BBA needing 12th), switches
every other programme off inside the rolled-back transaction, and a template lead with a
phone, an email, a city and CRM-note answers. AI stays off (rules only).
"""

from __future__ import annotations

import random
import uuid
from decimal import Decimal

import pytest

pytest.importorskip("fastapi")

from sqlalchemy import func, select, update  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.core.errors import BadRequestError  # noqa: E402
from app.models import (  # noqa: E402
    Conversation,
    DataPoint,
    Lead,
    Programme,
    ProgrammeEligibilityRule,
    QualificationAnswer,
    SuppressionEntry,
)
from app.services import console_service as service  # noqa: E402
from app.services.console_leads import RESET_REASON, TEST_PREFIX, TEST_SOURCE  # noqa: E402

pytestmark = pytest.mark.integration
SETTINGS = get_settings().model_copy(update={"ai_provider": "fake"})


@pytest.fixture
def world(db_session):
    tag = uuid.uuid4().hex[:6].upper()
    mba, bba = f"CON-MBA-{tag}", f"CON-BBA-{tag}"
    db_session.execute(update(Programme).values(is_active=False))  # rolled back afterwards
    db_session.add_all(
        [
            Programme(
                code=mba,
                name="Console Online MBA",
                university=f"Uni {tag}",
                level="pg",
                mode="online",
            ),  # fmt: skip
            Programme(
                code=bba,
                name="Console Online BBA",
                university=f"Uni {tag}",
                level="ug",
                mode="online",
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
    template = Lead(
        crm_lead_id=f"CON-{tag}",
        full_name="Rahul Sharma",
        first_name="Rahul",
        phone_e164=f"+9198{random.randint(10_000_000, 99_999_999)}",
        email=f"rahul-{tag.lower()}@example.com",
        city="Mumbai",
        status="ready",
        programme_code=mba,
        course_enquired="Online MBA",
    )
    db_session.add(template)
    db_session.flush()
    _answer(db_session, template, "decision_maker", "parents", "crm_note")
    _answer(db_session, template, "fee_fit", "emi", "conversation")
    return {"mba": mba, "bba": bba, "tag": tag, "template": template}


def _answer(db_session, lead, code, option_code, source):
    point = db_session.scalar(select(DataPoint).where(DataPoint.code == code))
    option = next(o for o in point.answer_options if o.code == option_code)
    db_session.add(
        QualificationAnswer(
            lead_id=lead.id,
            data_point_id=point.id,
            answer_option_id=option.id,
            source=source,
            confidence=Decimal("0.7"),
        )  # fmt: skip
    )
    db_session.flush()


def copy(db_session, world, **options):
    start = service.Start(template_lead_id=str(world["template"].id), **options)
    lead, outcome = service.create(db_session, start, settings=SETTINGS)
    return lead, outcome


def say(db_session, lead, *messages):
    outcome = None
    for text in messages:
        outcome = service.send(db_session, lead.id, text, settings=SETTINGS, gateway=None)
    return outcome


def suppression_count(db_session):
    return db_session.scalar(select(func.count()).select_from(SuppressionEntry))


# ---------------------------------------------------------------------------------------
def test_copy_has_no_contact_details_and_starts_the_chat(db_session, world):
    lead, outcome = copy(db_session, world)
    assert lead.crm_lead_id.startswith(f"{TEST_PREFIX}CON-{world['tag']}-")
    assert lead.lead_source == TEST_SOURCE
    assert lead.full_name == "Rahul Sharma (test)"
    assert (lead.phone_e164, lead.email, lead.city) == (None, None, None)
    assert lead.programme_code == world["mba"]
    assert lead.status == "in_outreach"
    assert outcome.replies[0].content.startswith("Hi Rahul, this is")
    assert outcome.conversation.channel == "webchat"
    assert lead.raw_import["test_console"]["template_lead_id"] == str(world["template"].id)


def test_crm_note_answers_copied_only_when_asked(db_session, world):
    plain, _ = copy(db_session, world)
    assert service.view(db_session, plain.id).answers == []
    noted, _ = copy(db_session, world, copy_answers=True)
    answers = service.view(db_session, noted.id).answers
    assert [(a["data_point"], a["option"], a["source"]) for a in answers] == [
        ("decision_maker", "parents", "crm_note")  # the conversation answer is not copied
    ]
    assert answers[0]["confirmed"] is False


def test_blank_test_lead(db_session, world):
    lead, outcome = service.create(
        db_session,
        service.Start(
            full_name="Sneha Patil", programme_code=world["mba"], preferred_language="hi"
        ),  # fmt: skip
        settings=SETTINGS,
    )
    assert lead.crm_lead_id.startswith(f"{TEST_PREFIX}BLANK-")
    assert outcome.replies[0].content.startswith("Namaste Sneha")


def test_a_test_stop_never_touches_the_suppression_list(db_session, world):
    lead, _ = copy(db_session, world)
    before = suppression_count(db_session)
    say(db_session, lead, "yes", "STOP")
    assert lead.do_not_contact is True and lead.close_reason == "opted_out"
    assert suppression_count(db_session) == before
    view = service.view(db_session, lead.id)
    assert view.consents[-1]["status"] == "withdrawn"
    lead2, _ = copy(db_session, world)
    say(db_session, lead2, "wrong number")
    assert suppression_count(db_session) == before
    assert world["template"].do_not_contact is False


def test_reset_archives_the_copy_and_starts_fresh(db_session, world):
    lead, first = copy(db_session, world, copy_answers=True)
    say(db_session, lead, "yes", "Graduate")
    fresh, outcome = service.reset(db_session, lead.id, settings=SETTINGS)
    assert fresh.id != lead.id
    assert (lead.status, lead.exclusion_reason) == ("excluded", RESET_REASON)
    assert db_session.get(Conversation, first.conversation.id).status == "closed"
    assert outcome.created and outcome.replies[0].content.startswith("Hi Rahul")
    assert fresh.raw_import["test_console"]["copy_answers"] is True
    assert [a["data_point"] for a in service.view(db_session, fresh.id).answers] == [
        "decision_maker"
    ]
    listed = service.list_test_leads(db_session)
    assert fresh in listed and lead in listed
    assert lead not in service.list_test_leads(db_session, include_archived=False)


def test_reset_keeps_the_original_programme_after_a_reroute(db_session, world):
    template = world["template"]
    template.programme_code = world["mba"]
    lead, _ = copy(db_session, world)
    say(db_session, lead, "yes", "12th", "Yes")  # offered the BBA, says yes
    assert lead.programme_code == world["bba"]
    fresh, _ = service.reset(db_session, lead.id, settings=SETTINGS)
    assert fresh.programme_code == world["mba"]


def test_real_leads_are_refused(db_session, world):
    real = world["template"]
    with pytest.raises(BadRequestError, match="never real leads"):
        service.view(db_session, real.id)
    with pytest.raises(BadRequestError):
        service.send(db_session, real.id, "hi", settings=SETTINGS, gateway=None)
    with pytest.raises(BadRequestError):
        service.reset(db_session, real.id, settings=SETTINGS)
    lead, _ = copy(db_session, world)
    with pytest.raises(BadRequestError, match="real lead as the template"):
        service.create(db_session, service.Start(template_lead_id=str(lead.id)),
                       settings=SETTINGS)  # fmt: skip


def test_console_view_after_a_chat(db_session, world):
    lead, _ = copy(db_session, world, copy_answers=True)
    say(db_session, lead, "yes", "Graduate", "64", "will I get a job after this?",
        "Can I talk to a person?")  # fmt: skip
    view = service.view(db_session, lead.id)
    answers = {a["data_point"]: a for a in view.answers}
    assert answers["highest_qualification"]["value"] == "Graduate"
    assert answers["highest_qualification"]["source"] == "conversation"
    assert answers["graduation_pct"]["value"] == "64%"
    assert answers["graduation_pct"]["message_id"] is not None
    assert answers["next_step_request"]["option"] == "callback_or_application"
    assert {m["data_point"] for m in view.missing_required} >= {"course_clarity", "fee_fit"}
    (mba,) = [e for e in view.eligibility if e["programme_code"] == world["mba"]]
    assert mba["status"] == "eligible" and mba["is_lead_programme"] is True
    assert [(o["kind"], o["detected_by"]) for o in view.objections] == [("placement", "rules")]
    note = view.state["handover"]["note"]
    assert note["reason"] == "asked_for_person"
    assert note["objections"] == ["placement"]


def test_test_leads_are_hidden_from_the_lead_screens(api_client, auth_headers, db_session, world):
    lead, _ = copy(db_session, world)
    headers = auth_headers("manager")
    found = api_client.get("/api/v1/leads", params={"q": "Rahul Sharma"}, headers=headers).json()
    ids = {item["id"] for item in found["items"]}
    assert str(world["template"].id) in ids and str(lead.id) not in ids
    by_id = api_client.get("/api/v1/leads", params={"q": lead.crm_lead_id}, headers=headers)
    assert by_id.json()["items"] == []
    assert api_client.get(f"/api/v1/leads/{lead.id}", headers=headers).status_code == 404


def test_through_the_api(api_client, auth_headers, db_session, world):
    # Keep this test deterministic even when the developer's .env enables a live AI provider.
    api_client.app.state.settings = api_client.app.state.settings.model_copy(
        update={"ai_provider": "fake"}
    )
    headers = auth_headers("manager")
    created = api_client.post(
        "/api/v1/console/test-leads",
        json={"template_lead_id": str(world["template"].id), "copy_answers": True},
        headers=headers,
    )
    assert created.status_code == 201, created.text
    view = created.json()
    lead_id = view["lead"]["id"]
    assert view["ai"]["ai_on"] is False and view["ai"]["provider"] == "fake"
    assert view["conversation"]["messages"][0]["quick_replies"][0] == "Yes, still interested"
    assert view["answers"][0]["data_point"] == "decision_maker"

    url = f"/api/v1/console/test-leads/{lead_id}"
    turn = api_client.post(f"{url}/messages", json={"quick_reply": "Yes, still interested"},
                           headers=headers).json()  # fmt: skip
    turn = api_client.post(f"{url}/messages", json={"text": "B.Com 2019, 64%"},
                           headers=headers).json()  # fmt: skip
    assert turn["detail"]["answers"][0]["data_point"] == "highest_qualification"
    assert turn["view"]["lead"]["status"] == "engaged"
    assert len(turn["view"]["conversation"]["messages"]) == 5

    listed = api_client.get("/api/v1/console/test-leads", headers=headers).json()
    assert listed[0]["id"] == lead_id and listed[0]["stage"] == "asking"
    reset = api_client.post(f"{url}/reset", headers=headers)
    assert reset.status_code == 201
    assert reset.json()["lead"]["id"] != lead_id
    old = api_client.get(url, headers=headers).json()
    assert old["lead"]["archived"] is True

    real = api_client.get(f"/api/v1/console/test-leads/{world['template'].id}", headers=headers)
    assert real.status_code == 400
    counsellor = auth_headers("counsellor")
    assert api_client.get(url, headers=counsellor).status_code == 403
