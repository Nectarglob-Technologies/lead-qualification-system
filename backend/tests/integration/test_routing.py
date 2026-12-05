"""Part 3 against your real database (rolled back): routing, deadlines, outcomes, My leads.

Every existing counsellor is marked away inside the test transaction, so only the test's own
counsellors can be chosen. Nothing is sent.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta

import pytest

pytest.importorskip("sqlalchemy")

from sqlalchemy import select, update  # noqa: E402

from app.core.config import Settings  # noqa: E402
from app.core.errors import BadRequestError, ForbiddenError  # noqa: E402
from app.models import (  # noqa: E402
    Assignment,
    Cadence,
    Callback,
    Campaign,
    CampaignEnrollment,
    Conversation,
    Disposition,
    Lead,
    StaffUser,
)
from app.services import routing_service  # noqa: E402

pytestmark = pytest.mark.integration
TEST_PASSWORD = "Blue-River-42!"  # same as tests/integration/conftest.py
SETTINGS = Settings(_env_file=None, app_env="test", ai_provider="fake", assignment_sla_minutes=120)


@pytest.fixture
def counsellors(db_session, make_staff):
    db_session.execute(
        update(StaffUser).where(StaffUser.role == "counsellor").values(is_available=False)
    )
    db_session.flush()

    def _make(name, *, languages=("en",), programmes=(), max_open=40, **fields):
        fields.setdefault("is_available", True)
        return make_staff(
            "counsellor",
            full_name=name,
            languages=list(languages),
            programme_codes=list(programmes),
            max_open_leads=max_open,
            **fields,
        )

    return _make


def _lead(db_session, **values) -> Lead:
    lead = Lead(
        crm_lead_id=f"ROUTE-{uuid.uuid4()}",
        full_name=values.pop("full_name", "Asha Rao"),
        first_name="Asha",
        phone_e164="+9171" + str(uuid.uuid4().int)[:8],
        lead_source="route-test",
        status=values.pop("status", "ready"),
        **values,
    )
    db_session.add(lead)
    db_session.flush()
    return lead


def _campaign(db_session, **values) -> Campaign:
    cadence = Cadence(name=f"Route cadence {uuid.uuid4().hex[:6]}", is_active=True)
    db_session.add(cadence)
    db_session.flush()
    campaign = Campaign(
        name=f"Route {uuid.uuid4().hex[:6]}", cadence_id=cadence.id, status="running", **values
    )
    db_session.add(campaign)
    db_session.flush()
    return campaign


def _active(db_session, lead):
    return routing_service.active_assignment(db_session, lead.id)


# --- choosing ---------------------------------------------------------------------------
def test_programme_then_language_then_fewest_open_leads(db_session, counsellors):
    hindi = counsellors("Hindi MBA", languages=("hi", "en"), programmes=("NVU-OMBA",))
    english = counsellors("English MBA", programmes=("NVU-OMBA",))
    counsellors("BBA only", languages=("hi",), programmes=("NVU-OBBA",))
    lead = _lead(db_session, programme_code="NVU-OMBA", preferred_language="Hindi")
    choice = routing_service.choose_counsellor(db_session, lead)
    assert (choice.staff.id, choice.reason) == (hindi.id, "language_match")

    tamil = _lead(db_session, programme_code="NVU-OMBA", preferred_language="ta")
    choice = routing_service.choose_counsellor(db_session, tamil)
    assert choice.reason == "programme_match" and choice.staff.id in {hindi.id, english.id}

    # load balance: give English three open leads, Hindi none -> Hindi wins for an unknown language
    for _ in range(3):
        routing_service._assign(
            db_session, _lead(db_session), english, reason="test", settings=SETTINGS
        )
    plain = _lead(db_session, programme_code="NVU-OMBA")
    choice = routing_service.choose_counsellor(db_session, plain)
    assert (choice.staff.id, choice.reason) == (hindi.id, "load_balance")


def test_full_or_away_counsellors_are_skipped(db_session, counsellors):
    full = counsellors("Full", max_open=1)
    routing_service._assign(db_session, _lead(db_session), full, reason="test", settings=SETTINGS)
    counsellors("Away", is_available=False)
    assert routing_service.choose_counsellor(db_session, _lead(db_session)) is None


# --- the routing job --------------------------------------------------------------------
def test_hot_and_handed_over_leads_are_assigned_and_campaigns_stop(db_session, counsellors):
    priya = counsellors("Priya")
    hot = _lead(db_session, current_tier="hot", current_score=85)
    handover = _lead(db_session, current_tier="warm", current_score=55)
    db_session.add(
        Conversation(
            lead_id=handover.id,
            channel="whatsapp",
            status="open",
            agent_state={"stage": "handover"},
        )
    )
    warm = _lead(db_session, current_tier="warm", current_score=60)
    campaign = _campaign(db_session, segment_filter={})
    db_session.add(
        CampaignEnrollment(
            campaign_id=campaign.id,
            lead_id=hot.id,
            cadence_id=campaign.cadence_id,
            status="active",
            current_step=1,
        )  # fmt: skip
    )
    db_session.flush()

    result = routing_service.RoutingResult()
    routing_service.route_waiting(db_session, settings=SETTINGS, result=result)

    for lead in (hot, handover):
        db_session.refresh(lead)
        assert lead.assigned_to == priya.id and lead.status == "with_counsellor"
        assignment = _active(db_session, lead)
        assert (
            assignment.sla_due_at is not None and assignment.tier_at_assignment == lead.current_tier
        )
    assert _active(db_session, warm) is None
    enrollment = db_session.scalar(
        select(CampaignEnrollment).where(CampaignEnrollment.lead_id == hot.id)
    )
    assert (enrollment.status, enrollment.stop_reason) == ("stopped", "assigned")


def test_missed_deadline_moves_the_lead_or_extends_it(db_session, counsellors):
    first = counsellors("First")
    lead = _lead(db_session, current_tier="hot")
    assignment = routing_service._assign(db_session, lead, first, reason="test", settings=SETTINGS)
    later = datetime.now(UTC) + timedelta(hours=3)

    # nobody else free: kept, new deadline
    result = routing_service.RoutingResult()
    routing_service.reassign_overdue(db_session, settings=SETTINGS, result=result, now=later)
    assert result.overdue_kept == 1 and assignment.status == "active"
    assert assignment.sla_due_at > later

    second = counsellors("Second")
    result = routing_service.RoutingResult()
    routing_service.reassign_overdue(
        db_session, settings=SETTINGS, result=result, now=later + timedelta(hours=3)
    )
    # The preserved local database may contain other overdue assignments; assert the target
    # assignment's outcome rather than treating unrelated records as test-owned rows.
    assert result.reassigned >= 1 and assignment.status == "reassigned"
    moved = _active(db_session, lead)
    assert moved.staff_id == second.id and moved.reassigned_from == assignment.id
    assert moved.assignment_reason == "reassigned_sla"


def test_newly_scored_hot_leads_can_be_assigned_immediately(db_session, counsellors):
    counsellors("Immediate assignment")
    hot = _lead(db_session, current_tier="hot", current_score=92)
    cold = _lead(db_session, current_tier="cold", current_score=18)

    result = routing_service.route_leads(db_session, [hot.id, cold.id], settings=SETTINGS)

    assert result.assigned == 1
    assert hot.assigned_to is not None and hot.status == "with_counsellor"
    assert cold.assigned_to is None


def test_contacted_leads_are_not_reassigned(db_session, counsellors):
    first = counsellors("First")
    counsellors("Second")
    lead = _lead(db_session, current_tier="hot")
    assignment = routing_service._assign(db_session, lead, first, reason="test", settings=SETTINGS)
    routing_service.record_outcome(db_session, lead.id, first, disposition="no_answer")
    result = routing_service.RoutingResult()
    routing_service.reassign_overdue(
        db_session, settings=SETTINGS, result=result, now=datetime.now(UTC) + timedelta(days=1)
    )
    # Other preserved leads can be overdue in the local database; this contacted assignment
    # itself must stay with its counsellor.
    assert assignment.first_contact_at is not None and assignment.status == "active"


# --- outcomes ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("disposition", "status", "close_reason", "open_after"),
    [
        ("enrolled", "enrolled", None, False),
        ("fee_paid", "enrolled", None, False),
        ("not_interested", "closed", "not_interested", False),
        ("wrong_number", "closed", "wrong_number", False),
        ("connected", "with_counsellor", None, True),
        ("application_started", "with_counsellor", None, True),
    ],
)
def test_outcome_effects(db_session, counsellors, disposition, status, close_reason, open_after):
    priya = counsellors("Priya")
    lead = _lead(db_session)
    assignment = routing_service._assign(db_session, lead, priya, reason="test", settings=SETTINGS)
    routing_service.record_outcome(
        db_session, lead.id, priya, disposition=disposition, notes=" ok "
    )
    db_session.refresh(lead)
    assert lead.status == status and lead.close_reason == close_reason
    assert (assignment.status == "active") is open_after
    assert assignment.first_contact_at is not None
    row = db_session.scalar(select(Disposition).where(Disposition.lead_id == lead.id))
    assert row.notes == "ok" and row.staff_id == priya.id


def test_call_back_later_and_revisit(db_session, counsellors):
    priya = counsellors("Priya")
    lead = _lead(db_session)
    routing_service._assign(db_session, lead, priya, reason="test", settings=SETTINGS)
    with pytest.raises(BadRequestError, match="future"):
        routing_service.record_outcome(db_session, lead.id, priya, disposition="call_back_later")
    due = datetime.now(UTC) + timedelta(days=1)
    routing_service.record_outcome(
        db_session, lead.id, priya, disposition="call_back_later", callback_at=due
    )
    callback = db_session.scalar(select(Callback).where(Callback.lead_id == lead.id))
    assert callback.status == "pending" and callback.staff_id == priya.id
    assert routing_service.my_leads(db_session, priya)[0]["next_callback_at"] == callback.due_at

    revisit = date.today() + timedelta(days=30)
    routing_service.record_outcome(
        db_session, lead.id, priya, disposition="revisit_later", revisit_on=revisit
    )
    db_session.refresh(lead)
    assert callback.status == "done"
    assert lead.status == "nurture" and lead.assigned_to is None and lead.next_action_at is not None
    assert _active(db_session, lead) is None
    assert routing_service.my_leads(db_session, priya) == []

    # revisit reached -> open for campaigns again
    lead.next_action_at = datetime.now(UTC) - timedelta(minutes=1)
    db_session.flush()
    routing_service.revisit_due(db_session)
    db_session.refresh(lead)
    assert lead.next_action_at is None and lead.status == "nurture"


def test_a_counsellor_only_works_on_their_own_leads(db_session, counsellors, make_staff):
    priya = counsellors("Priya")
    other = counsellors("Other")
    lead = _lead(db_session)
    routing_service._assign(db_session, lead, priya, reason="test", settings=SETTINGS)
    with pytest.raises(ForbiddenError):
        routing_service.record_outcome(db_session, lead.id, other, disposition="connected")
    manager = make_staff("manager")
    routing_service.record_outcome(db_session, lead.id, manager, disposition="connected")
    assert routing_service.my_leads(db_session, other) == []
    assert [
        i["lead_id"] for i in routing_service.my_leads(db_session, manager, staff_id=priya.id)
    ] == [lead.id]


def test_manual_assign_moves_the_lead(db_session, counsellors):
    priya = counsellors("Priya")
    rahul = counsellors("Rahul")
    lead = _lead(db_session)
    first = routing_service.assign(db_session, lead.id, priya.id, settings=SETTINGS, actor=None)
    with pytest.raises(BadRequestError, match="already assigned"):
        routing_service.assign(db_session, lead.id, priya.id, settings=SETTINGS, actor=None)
    moved = routing_service.assign(db_session, lead.id, rahul.id, settings=SETTINGS, actor=None)
    assert first.status == "reassigned" and moved.reassigned_from == first.id
    db_session.refresh(lead)
    assert lead.assigned_to == rahul.id


def test_assigned_leads_are_not_enrolled_in_campaigns(db_session, counsellors):
    from app.services import campaign_service

    priya = counsellors("Priya")
    lead = _lead(db_session)
    routing_service._assign(db_session, lead, priya, reason="test", settings=SETTINGS)
    campaign = _campaign(db_session, segment_filter={"lead_source": ["route-test"]})
    query = campaign_service.candidate_query(campaign, today=date.today())
    ids = set(db_session.scalars(query.with_only_columns(Lead.id)))
    assert lead.id not in ids


# --- the API ----------------------------------------------------------------------------
def _login(api_client, user):
    token = api_client.post(
        "/api/v1/auth/login", json={"email": user.email, "password": TEST_PASSWORD}
    )
    assert token.status_code == 200, token.text
    return {"Authorization": f"Bearer {token.json()['access_token']}"}


def test_my_leads_api(api_client, db_session, counsellors, make_staff):
    priya = counsellors("Priya")
    rahul = counsellors("Rahul")
    lead = _lead(db_session, current_tier="hot", ai_summary="Wants the online MBA.")
    routing_service._assign(db_session, lead, priya, reason="test", settings=SETTINGS)
    mine, theirs = _login(api_client, priya), _login(api_client, rahul)

    listed = api_client.get("/api/v1/my-leads", headers=mine).json()
    assert [row["lead_id"] for row in listed] == [str(lead.id)]
    assert api_client.get("/api/v1/my-leads", headers=theirs).json() == []
    assert (
        api_client.get(f"/api/v1/my-leads/{lead.id}", headers=mine).json()["summary"]
        == "Wants the online MBA."
    )
    assert api_client.get(f"/api/v1/my-leads/{lead.id}", headers=theirs).status_code == 403

    bad = api_client.post(
        f"/api/v1/leads/{lead.id}/outcomes", json={"disposition": "maybe"}, headers=mine
    )
    assert bad.status_code == 400
    saved = api_client.post(
        f"/api/v1/leads/{lead.id}/outcomes", json={"disposition": "connected"}, headers=mine
    )
    assert saved.status_code == 201 and saved.json()["assignment_open"] is True

    assert (
        api_client.post(
            f"/api/v1/leads/{lead.id}/assign", json={"staff_id": str(rahul.id)}, headers=mine
        ).status_code
        == 403
    )
    manager = _login(api_client, make_staff("manager"))
    moved = api_client.post(
        f"/api/v1/leads/{lead.id}/assign", json={"staff_id": str(rahul.id)}, headers=manager
    )
    assert moved.status_code == 200, moved.text
    names = {
        c["full_name"]: c for c in api_client.get("/api/v1/counsellors", headers=manager).json()
    }
    assert names["Rahul"]["open_leads"] == 1 and names["Priya"]["open_leads"] == 0
    active = select(Assignment.staff_id).where(
        Assignment.lead_id == lead.id, Assignment.status == "active"
    )
    assert db_session.scalar(active) == rahul.id
