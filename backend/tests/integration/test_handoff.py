"""Part 4 against your real database (rolled back): AI <-> counsellor hand-off, reports,
privacy, deactivated counsellors. Nothing is sent (messages are only queued)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest

pytest.importorskip("sqlalchemy")

from sqlalchemy import select, update  # noqa: E402

from app.core.config import Settings, get_settings  # noqa: E402
from app.core.errors import ConflictError, ForbiddenError  # noqa: E402
from app.models import (  # noqa: E402
    Conversation,
    Lead,
    Message,
    StaffUser,
    SuppressionEntry,
    Touchpoint,
)
from app.services import (  # noqa: E402
    conversation_service,
    handoff_service,
    privacy_service,
    reports_service,
    routing_service,
)
from app.services.agent.state import AgentState  # noqa: E402

pytestmark = pytest.mark.integration
SETTINGS = Settings(_env_file=None, app_env="test", ai_provider="fake", assignment_sla_minutes=120)
TEST_PASSWORD = "Blue-River-42!"  # same as tests/integration/conftest.py


@pytest.fixture
def counsellor(db_session, make_staff):
    db_session.execute(
        update(StaffUser).where(StaffUser.role == "counsellor").values(is_available=False)
    )
    db_session.flush()

    def _make(name, **fields):
        return make_staff("counsellor", full_name=name, languages=["en"], programme_codes=[],
                          max_open_leads=40, is_available=True, **fields)  # fmt: skip

    return _make


def _lead(db_session, **values) -> Lead:
    lead = Lead(
        crm_lead_id=f"HAND-{uuid.uuid4()}",
        full_name=values.pop("full_name", "Asha Rao"),
        first_name="Asha",
        phone_e164="+9172" + str(uuid.uuid4().int)[:8],
        email=values.pop("email", f"asha.{uuid.uuid4().hex[:6]}@example.com"),
        lead_source="handoff-test",
        status=values.pop("status", "engaged"),
        **values,
    )
    db_session.add(lead)
    db_session.flush()
    return lead


def _chat(db_session, lead, *, stage="asking", window=True, **state) -> Conversation:
    chat = Conversation(
        lead_id=lead.id,
        channel="whatsapp",
        status="open",
        agent_state=AgentState(stage=stage, **state).to_dict(),
        service_window_ends_at=datetime.now(UTC)
        + (timedelta(hours=5) if window else -timedelta(hours=1)),
    )
    db_session.add(chat)
    db_session.flush()
    return chat


def _student(db_session, chat, text="hello") -> Message:
    message = Message(conversation_id=chat.id, lead_id=chat.lead_id, direction="inbound",
                      sender="student", content=text)  # fmt: skip
    db_session.add(message)
    db_session.flush()
    return message


# --- routing rules ------------------------------------------------------------------------
def test_finished_warm_leads_go_to_a_counsellor_cold_ones_do_not(db_session, counsellor):
    counsellor("Priya")
    warm = _lead(db_session, current_tier="warm", current_score=55)
    cold = _lead(db_session, current_tier="cold", current_score=20)
    _chat(db_session, warm, stage="done")
    _chat(db_session, cold, stage="done")
    routing_service.route_waiting(
        db_session, settings=SETTINGS, result=routing_service.RoutingResult()
    )
    db_session.refresh(warm)
    db_session.refresh(cold)
    assert warm.status == "with_counsellor" and cold.assigned_to is None


def test_assignment_tells_the_student_who_will_contact_them(db_session, counsellor):
    priya = counsellor("Priya Nair")
    lead = _lead(db_session, current_tier="hot")
    chat = _chat(db_session, lead, stage="handover", handover={"reason": "asked_for_person"})
    closed = _lead(db_session, current_tier="hot")
    _chat(db_session, closed, stage="handover", window=False)
    routing_service.route_waiting(
        db_session, settings=SETTINGS, result=routing_service.RoutingResult()
    )
    sent = db_session.scalars(select(Message).where(Message.conversation_id == chat.id)).all()
    assert [m.content for m in sent] == [
        "Hi Asha, Priya from Yangpoo admissions will contact you within 2 hours."
    ]
    assert sent[0].sender == "system" and sent[0].touchpoint_id is not None
    assert db_session.scalar(select(Message.id).where(Message.lead_id == closed.id)) is None
    info = handoff_service.chat_info(db_session, lead)
    assert info["handover_label"] == "Student asked for a person" and priya


# --- take over / reply / hand back --------------------------------------------------------
def test_counsellor_mode_silences_the_ai_but_stop_still_works(db_session, counsellor):
    priya = counsellor("Priya")
    lead = _lead(db_session)
    routing_service._assign(db_session, lead, priya, reason="test", settings=SETTINGS)
    chat = _chat(db_session, lead)
    info = handoff_service.take_over(db_session, lead.id, priya)
    assert info["mode"] == "counsellor" and info["taken_by"] == "Priya"
    settings = get_settings()
    quiet = conversation_service.post_message(
        db_session, chat.id, "what are the fees?", settings=settings
    )
    assert quiet.replies == [] and quiet.detail == {"counsellor_mode": True}
    assert handoff_service.unread_counts(db_session, [lead.id])[lead.id] >= 1
    handoff_service.mark_seen(db_session, lead.id, priya)
    assert handoff_service.unread_counts(db_session, [lead.id])[lead.id] == 0
    stop = conversation_service.post_message(db_session, chat.id, "STOP", settings=settings)
    assert stop.detail.get("counsellor_mode") is None  # the agent handled it


def test_reply_needs_the_window_and_counts_as_first_contact(db_session, counsellor):
    priya = counsellor("Priya")
    other = counsellor("Other")
    lead = _lead(db_session)
    assignment = routing_service._assign(db_session, lead, priya, reason="test", settings=SETTINGS)
    chat = _chat(db_session, lead, window=False)
    with pytest.raises(ConflictError, match="24 hours"):
        handoff_service.send_reply(db_session, lead.id, priya, "Hi Asha", settings=SETTINGS)
    chat.service_window_ends_at = datetime.now(UTC) + timedelta(hours=3)
    db_session.flush()
    with pytest.raises(ForbiddenError):
        handoff_service.send_reply(db_session, lead.id, other, "Hi", settings=SETTINGS)
    message = handoff_service.send_reply(
        db_session, lead.id, priya, " Hi Asha, Priya here ", settings=SETTINGS
    )
    assert (message.sender, message.content) == ("counsellor", "Hi Asha, Priya here")
    assert db_session.get(Touchpoint, message.touchpoint_id).status == "queued"
    assert assignment.first_contact_at is not None
    assert AgentState.from_dict(chat.agent_state).human["name"] == "Priya"
    info = handoff_service.hand_back(db_session, lead.id, priya)
    assert info["mode"] == "ai"


def test_hand_back_after_handover_lets_the_ai_continue(db_session, counsellor):
    priya = counsellor("Priya")
    lead = _lead(db_session)
    routing_service._assign(db_session, lead, priya, reason="test", settings=SETTINGS)
    chat = _chat(db_session, lead, stage="handover", handover={"reason": "asked_for_person"})
    handoff_service.take_over(db_session, lead.id, priya)
    handoff_service.hand_back(db_session, lead.id, priya)
    state = AgentState.from_dict(chat.agent_state)
    assert state.stage == "asking" and state.handover is None and state.human is None


# --- deactivated counsellor ---------------------------------------------------------------
def test_deactivated_counsellors_leads_move_at_once(db_session, counsellor):
    gone = counsellor("Gone")
    here = counsellor("Here")
    lead = _lead(db_session)
    old = routing_service._assign(db_session, lead, gone, reason="test", settings=SETTINGS)
    old.first_contact_at = datetime.now(UTC)  # even contacted leads move
    gone.is_active = False
    db_session.flush()
    result = routing_service.RoutingResult()
    routing_service.reassign_from_inactive(db_session, settings=SETTINGS, result=result)
    assert result.reassigned == 1 and old.status == "reassigned"
    assert routing_service.active_assignment(db_session, lead.id).staff_id == here.id


# --- reports and privacy ------------------------------------------------------------------
def test_report_counts_the_funnel(db_session, counsellor):
    priya = counsellor("Priya")
    since = datetime.now(UTC) - timedelta(minutes=5)
    a = _lead(db_session, current_tier="hot")
    a.last_outbound_at = a.last_inbound_at = datetime.now(UTC)
    _lead(db_session, current_tier="cold")
    routing_service._assign(db_session, a, priya, reason="test", settings=SETTINGS)
    db_session.flush()
    report = reports_service.summary(db_session, since, datetime.now(UTC) + timedelta(minutes=1))
    row = next(r for r in report["by_source"] if r["source"] == "handoff-test")
    assert (row["arrived"], row["contacted"], row["replied"], row["qualified"],
            row["with_counsellor"]) == (2, 1, 1, 1, 1)  # fmt: skip
    assert any(c["counsellor"] == "Priya" and c["assigned"] == 1 for c in report["counsellors"])


def test_export_and_erase(db_session, make_staff):
    admin = make_staff("admin")
    lead = _lead(db_session, full_name="Ravi Kumar")
    chat = _chat(db_session, lead, notes=["call after 6"])
    _student(db_session, chat, "my email is ravi@example.com")
    data = privacy_service.export_lead(db_session, lead.id, admin)
    assert data["lead"]["full_name"] == "Ravi Kumar" and data["messages"]
    phone, email = lead.phone_e164, lead.email
    privacy_service.erase_lead(db_session, lead.id, admin, reason="student asked")
    db_session.refresh(lead)
    assert (lead.full_name, lead.phone_e164, lead.email) == ("[erased]", None, None)
    assert lead.do_not_contact and lead.status == "closed"
    contents = db_session.scalars(select(Message.content).where(Message.lead_id == lead.id)).all()
    assert set(contents) == {"[erased]"}
    assert "notes" not in chat.agent_state
    listed = (SuppressionEntry.phone_e164 == phone) | (SuppressionEntry.email == email)
    on_list = db_session.scalars(select(SuppressionEntry.reason).where(listed)).all()
    assert len(on_list) == 2


# --- the API ------------------------------------------------------------------------------
def _login(api_client, user):
    token = api_client.post(
        "/api/v1/auth/login", json={"email": user.email, "password": TEST_PASSWORD}
    )
    assert token.status_code == 200, token.text
    return {"Authorization": f"Bearer {token.json()['access_token']}"}


def test_counsellor_sees_the_handover_note_as_text(api_client, db_session, counsellor):
    priya = counsellor("Priya")
    lead = _lead(db_session, current_tier="hot")
    routing_service._assign(db_session, lead, priya, reason="test", settings=SETTINGS)
    note = {
        "reason": "asked_for_person",
        "reason_text": "Asked to talk to a person",
        "programme": "Online MBA",
        "answers": {"Budget": "Up to 2 lakh"},
        "eligibility_summary": "Eligible: graduation meets the 50% minimum",
    }
    _chat(db_session, lead, stage="handover", handover={"reason": "asked_for_person", "note": note})
    detail = api_client.get(f"/api/v1/my-leads/{lead.id}", headers=_login(api_client, priya))
    assert detail.status_code == 200, detail.text  # was a 500: the record went into a text field
    text = detail.json()["chat"]["handover_note"]
    assert text.startswith("Reason: Asked to talk to a person")
    assert "- Budget: Up to 2 lakh" in text and "Eligibility: Eligible" in text


def test_chat_api_and_counts(api_client, db_session, counsellor, make_staff):
    priya = counsellor("Priya")
    other = counsellor("Other")
    lead = _lead(db_session, current_tier="hot")
    routing_service._assign(db_session, lead, priya, reason="test", settings=SETTINGS)
    chat = _chat(db_session, lead)
    _student(db_session, chat)
    mine, theirs = _login(api_client, priya), _login(api_client, other)
    counts = api_client.get("/api/v1/my-leads/counts", headers=mine).json()
    assert counts["open"] >= 1 and counts["unread"] >= 1 and counts["not_contacted"] >= 1
    detail = api_client.get(f"/api/v1/my-leads/{lead.id}", headers=mine).json()
    assert detail["chat"]["mode"] == "ai" and detail["chat"]["window_open"] is True
    assert api_client.post(f"/api/v1/leads/{lead.id}/chat/reply", json={"text": "Hi"},
                           headers=theirs).status_code == 403  # fmt: skip
    sent = api_client.post(f"/api/v1/leads/{lead.id}/chat/reply", json={"text": "Hi"}, headers=mine)
    assert sent.status_code == 201 and sent.json()["chat"]["mode"] == "counsellor"
    assert api_client.post(f"/api/v1/my-leads/{lead.id}/seen", headers=mine).status_code == 204
    manager = _login(api_client, make_staff("manager"))
    assert api_client.get("/api/v1/reports/summary?days=7", headers=manager).status_code == 200
    assert api_client.get("/api/v1/system/problems", headers=manager).status_code == 200
    assert api_client.get(f"/api/v1/leads/{lead.id}/export", headers=manager).status_code == 403
