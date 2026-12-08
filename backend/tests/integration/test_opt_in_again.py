"""Opting back in after STOP: the student's START keyword and the admin's Lift opt-out."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest

pytest.importorskip("sqlalchemy")

from sqlalchemy import select, text  # noqa: E402

from app.core.config import Settings  # noqa: E402
from app.core.errors import BadRequestError  # noqa: E402
from app.integrations.whatsapp.fake import FakeWhatsAppTransport  # noqa: E402
from app.models import (  # noqa: E402
    ConsentRecord,
    Conversation,
    Lead,
    Message,
    SuppressionEntry,
    WhatsAppWebhookEvent,
)
from app.services import (  # noqa: E402
    conversation_service,
    email_service,
    lead_cleaning,
    optin_service,
    whatsapp_service,
)
from app.services.agent.replies import phrase  # noqa: E402

pytestmark = pytest.mark.integration
SETTINGS = Settings(_env_file=None, app_env="test", ai_provider="fake", whatsapp_enabled=True)


@pytest.fixture(autouse=True)
def require_whatsapp_migration(db_session):
    present = db_session.execute(text("SELECT to_regclass('lq.whatsapp_identity')")).scalar()
    if present is None:
        pytest.skip("apply migration 0004 to run WhatsApp processing tests")


def _number() -> str:
    return "+9171" + str(uuid.uuid4().int)[:8]


def _lead(db_session, **values) -> Lead:
    number = _number()
    lead = Lead(
        crm_lead_id=f"OPTIN-{uuid.uuid4()}",
        full_name="Opt in test",
        phone_e164=number,
        email=f"optin-{uuid.uuid4().hex[:10]}@example.com",
        status="engaged",
        **values,
    )
    db_session.add(lead)
    db_session.flush()
    for channel in ("whatsapp", "email"):
        db_session.add(
            ConsentRecord(lead_id=lead.id, channel=channel, status="granted", source="test")
        )
    db_session.flush()
    return lead


def _stop(db_session, lead: Lead) -> None:
    """The same STOP handling the agent applies."""
    conversation = Conversation(
        lead_id=lead.id, channel="whatsapp", status="open", agent_state={"language": "en"}
    )
    db_session.add(conversation)
    db_session.flush()
    message = Message(
        conversation_id=conversation.id,
        lead_id=lead.id,
        direction="inbound",
        sender="student",
        content_type="text",
        content="STOP",
    )
    db_session.add(message)
    db_session.flush()
    conversation_service._opt_out(db_session, lead, conversation, message, "stop")
    db_session.flush()


def _incoming(db_session, lead: Lead, body: str) -> WhatsAppWebhookEvent:
    event = WhatsAppWebhookEvent(
        business_account_id="test-waba",
        phone_number_id="test-phone",
        event_key=f"in:{uuid.uuid4()}",
        event_type="incoming_message",
        provider_message_id=f"wamid-optin-{uuid.uuid4()}",
        payload={
            "from_number": lead.phone_e164.lstrip("+"),
            "timestamp": datetime.now(UTC).isoformat(),
            "message_type": "text",
            "text": body,
            "quick_reply_id": None,
        },
    )
    db_session.add(event)
    db_session.flush()
    whatsapp_service.process_event(db_session, event, settings=SETTINGS)
    assert event.processing_status == "processed", event.last_error
    return event


def _outbound(db_session, lead: Lead) -> list[Message]:
    return list(
        db_session.scalars(
            select(Message).where(Message.lead_id == lead.id, Message.direction == "outbound")
        )
    )


@pytest.mark.parametrize("body", ["START", "subscribe", "Unstop", " start again! "])
def test_keywords_are_recognised(body):
    assert optin_service.is_start_keyword(body)


@pytest.mark.parametrize("body", ["", None, "start the course", "please start", "stop"])
def test_other_messages_are_not_keywords(body):
    assert not optin_service.is_start_keyword(body)


def test_start_after_stop_restores_whatsapp_only(db_session):
    lead = _lead(db_session)
    _stop(db_session, lead)
    assert lead.do_not_contact and lead.status == "closed"
    assert lead_cleaning.suppressed(db_session, lead) == "opted_out"

    event = _incoming(db_session, lead, "START")

    assert event.payload.get("outcome") == "start_again"
    assert lead.do_not_contact is False
    assert lead.status == "engaged" and lead.close_reason is None
    assert lead_cleaning.suppressed(db_session, lead) is None
    latest = db_session.scalars(
        select(ConsentRecord)
        .where(ConsentRecord.lead_id == lead.id)
        .order_by(ConsentRecord.recorded_at.desc(), ConsentRecord.id.desc())
    ).first()
    assert (latest.channel, latest.status, latest.source) == (
        "whatsapp",
        "granted",
        "start_keyword",
    )
    # Email stays off: the STOP's "all" record is still the latest one for email
    assert email_service.lead_problem(db_session, lead) == (
        "Email consent was withdrawn (unsubscribed)"
    )
    # One confirmation, in a new open chat with the 24-hour window open, and it is sent
    replies = _outbound(db_session, lead)
    assert [m.content for m in replies] == [phrase("start_again", "en")]
    chat = db_session.get(Conversation, replies[0].conversation_id)
    assert chat.status == "open" and chat.service_window_ends_at is not None
    transport = FakeWhatsAppTransport()
    assert whatsapp_service.process_outbound(db_session, transport, settings=None) >= 1
    assert any(sent.text == phrase("start_again", "en") for sent in transport.sent)


def test_stop_after_start_blocks_again_and_start_works_again(db_session):
    lead = _lead(db_session)
    _stop(db_session, lead)
    _incoming(db_session, lead, "START")
    _stop(db_session, lead)
    assert lead.do_not_contact and lead_cleaning.suppressed(db_session, lead) == "opted_out"
    event = _incoming(db_session, lead, "hello")
    assert event.payload.get("outcome") == "saved_no_reply_opted_out"
    event = _incoming(db_session, lead, "start again")
    assert event.payload.get("outcome") == "start_again"
    assert lead.do_not_contact is False


def test_start_without_an_opt_out_goes_to_the_agent(db_session):
    lead = _lead(db_session)
    event = _incoming(db_session, lead, "START")
    assert event.payload.get("outcome") not in ("start_again", "saved_no_reply_start_needs_admin")
    assert not db_session.scalars(
        select(ConsentRecord).where(
            ConsentRecord.lead_id == lead.id, ConsentRecord.source == "start_keyword"
        )
    ).all()


def test_start_is_refused_when_another_block_exists(db_session):
    lead = _lead(db_session)
    _stop(db_session, lead)
    db_session.add(SuppressionEntry(phone_e164=lead.phone_e164 + "0", reason="legal"))
    lead.alt_phone_e164 = lead.phone_e164 + "0"
    db_session.flush()

    event = _incoming(db_session, lead, "START")

    assert event.payload.get("outcome") == "saved_no_reply_start_needs_admin"
    assert lead.do_not_contact is True and lead.status == "closed"
    assert _outbound(db_session, lead) == []
    saved = db_session.get(Message, event.message_id)
    assert saved.payload["start_request"] == "needs_admin"
    assert optin_service.start_requested(db_session, lead)


def test_start_is_refused_when_staff_set_do_not_contact(db_session):
    lead = _lead(db_session, do_not_contact=True)
    event = _incoming(db_session, lead, "START")
    assert event.payload.get("outcome") == "saved_no_reply_start_needs_admin"
    assert lead.do_not_contact is True


def test_start_is_refused_for_an_erased_lead(db_session):
    lead = _lead(db_session)
    _stop(db_session, lead)
    lead.full_name = "[erased]"
    db_session.flush()
    assert optin_service.start_refusal(db_session, lead) == "the lead's data was erased"


# ---------------------------------------------------------------------------------------
# Admin: Lift opt-out
# ---------------------------------------------------------------------------------------
NOTE = "Student called the office on 8 Dec and asked to be contacted again."


def test_lift_needs_an_admin(api_client, auth_headers, db_session):
    lead = _lead(db_session)
    _stop(db_session, lead)
    body = {"channels": "whatsapp", "note": NOTE}
    for role in ("manager", "counsellor"):
        response = api_client.post(
            f"/api/v1/leads/{lead.id}/lift-opt-out", json=body, headers=auth_headers(role)
        )
        assert response.status_code == 403, response.text


def test_lift_needs_a_note(api_client, auth_headers, db_session):
    lead = _lead(db_session)
    _stop(db_session, lead)
    headers = auth_headers("admin")
    for body in ({"channels": "all"}, {"channels": "all", "note": "ok"}):
        response = api_client.post(
            f"/api/v1/leads/{lead.id}/lift-opt-out", json=body, headers=headers
        )
        assert response.status_code == 422, response.text


def test_admin_lifts_whatsapp_and_email_with_a_note(api_client, auth_headers, db_session):
    lead = _lead(db_session)
    _stop(db_session, lead)
    lead_cleaning.add_suppression(db_session, phone=lead.phone_e164, email=None, reason="legal")
    headers = auth_headers("admin")
    detail = api_client.get(f"/api/v1/leads/{lead.id}", headers=headers).json()
    assert detail["do_not_contact"] is True
    assert detail["suppression_reasons"] == ["opted_out"]  # the phone entry already existed

    response = api_client.post(
        f"/api/v1/leads/{lead.id}/lift-opt-out",
        json={"channels": "all", "note": NOTE},
        headers=headers,
    )

    assert response.status_code == 200, response.text
    out = response.json()
    assert sorted(out["granted"]) == ["email", "whatsapp"]
    assert out["suppression_removed"] == 2 and out["reopened"] is True
    assert out["lead"]["do_not_contact"] is False
    assert out["lead"]["status"] == "ready"
    assert out["lead"]["suppression_reasons"] == []
    db_session.refresh(lead)
    assert email_service.lead_problem(db_session, lead) is None
    granted = db_session.scalars(
        select(ConsentRecord).where(
            ConsentRecord.lead_id == lead.id, ConsentRecord.source == "staff_lift_opt_out"
        )
    ).all()
    assert {r.evidence["note"] for r in granted} == {NOTE}


def test_admin_can_restore_email_after_a_start(db_session, make_staff):
    lead = _lead(db_session)
    _stop(db_session, lead)
    _incoming(db_session, lead, "START")
    admin = make_staff("admin")
    result = optin_service.lift_opt_out(db_session, lead, channels="email", note=NOTE, actor=admin)
    assert result.granted == ["email"]
    assert email_service.lead_problem(db_session, lead) is None


def test_lift_refuses_a_lead_that_never_opted_out(db_session, make_staff):
    lead = _lead(db_session)
    with pytest.raises(BadRequestError, match="has not opted out"):
        optin_service.lift_opt_out(
            db_session, lead, channels="all", note=NOTE, actor=make_staff("admin")
        )
