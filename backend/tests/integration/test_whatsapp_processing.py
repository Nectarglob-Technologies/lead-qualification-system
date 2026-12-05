"""WhatsApp delivery callback processing against the migrated PostgreSQL schema."""

from __future__ import annotations

import hashlib
import hmac
import json
import uuid
from datetime import UTC, datetime, timedelta

import pytest

pytest.importorskip("sqlalchemy")

from sqlalchemy import text  # noqa: E402

from app.core.config import Settings  # noqa: E402
from app.core.errors import BadRequestError  # noqa: E402
from app.db.session import get_db  # noqa: E402
from app.integrations.whatsapp.fake import FakeWhatsAppTransport  # noqa: E402
from app.main import create_app  # noqa: E402
from app.models import (  # noqa: E402
    ConsentRecord,
    Conversation,
    Lead,
    Message,
    MessageTemplate,
    Touchpoint,
    WhatsAppIdentity,
    WhatsAppWebhookEvent,
)
from app.services import conversation_service  # noqa: E402
from app.services.whatsapp_service import process_event, process_outbound  # noqa: E402

pytestmark = pytest.mark.integration


def test_signed_webhook_posts_are_deduplicated_in_the_inbox(db_session):
    secret = "unit-test-webhook-app-secret"
    settings = Settings(
        _env_file=None,
        app_env="test",
        jwt_secret_key="test-webhook-secret-key-0123456789-abcdef",
        whatsapp_enabled=True,
        whatsapp_app_secret=secret,
        whatsapp_verify_token="unit-test-webhook-verify-token",
        whatsapp_business_account_id="test-waba-route",
        whatsapp_phone_number_id="test-phone-route",
    )
    app = create_app(settings)
    app.dependency_overrides[get_db] = lambda: db_session
    payload = {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": "test-waba-route",
                "changes": [
                    {
                        "field": "messages",
                        "value": {
                            "metadata": {"phone_number_id": "test-phone-route"},
                            "messages": [
                                {
                                    "from": "919876543210",
                                    "id": "wamid-route-dedup-test",
                                    "timestamp": "1770000000",
                                    "type": "text",
                                    "text": {"body": "Hello from a test"},
                                }
                            ],
                        },
                    }
                ],
            }
        ],
    }
    body = json.dumps(payload).encode()
    digest = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    from fastapi.testclient import TestClient

    with TestClient(app) as client:
        for _ in range(2):
            response = client.post(
                "/webhooks/whatsapp",
                content=body,
                headers={
                    "Content-Type": "application/json",
                    "X-Hub-Signature-256": f"sha256={digest}",
                },
            )
            assert response.status_code == 200

    assert (
        db_session.query(WhatsAppWebhookEvent)
        .filter_by(business_account_id="test-waba-route", event_key="in:wamid-route-dedup-test")
        .count()
        == 1
    )


@pytest.fixture(autouse=True)
def require_whatsapp_migration(db_session):
    present = db_session.execute(text("SELECT to_regclass('lq.whatsapp_identity')")).scalar()
    if present is None:
        pytest.skip("apply migration 0004 to run WhatsApp processing tests")


def test_incoming_message_matches_lead_and_runs_the_existing_agent(db_session):
    lead = Lead(
        crm_lead_id=f"WA-INBOUND-{uuid.uuid4()}",
        full_name="WhatsApp inbound test",
        phone_e164="+919876543211",
    )
    db_session.add(lead)
    db_session.flush()
    event = WhatsAppWebhookEvent(
        business_account_id="test-waba",
        phone_number_id="test-phone",
        event_key="incoming-agent-test",
        event_type="incoming_message",
        provider_message_id=f"wamid-in-{uuid.uuid4()}",
        whatsapp_user_id="test-bsuid-inbound",
        payload={
            "from_number": "919876543211",
            "timestamp": datetime.now(UTC).isoformat(),
            "message_type": "text",
            "text": "Hi, I am interested",
            "quick_reply_id": None,
        },
    )
    db_session.add(event)
    db_session.flush()

    settings = Settings(_env_file=None, app_env="test", ai_provider="fake")
    process_event(db_session, event, settings=settings)

    assert event.processing_status == "processed"
    assert event.lead_id == lead.id
    assert event.message_id is not None
    assert event.payload.get("text") is None  # processed inbox rows don't retain message text
    identity = (
        db_session.query(WhatsAppIdentity)
        .filter_by(business_account_id="test-waba", whatsapp_user_id="test-bsuid-inbound")
        .one()
    )
    assert identity.lead_id == lead.id
    conversation = (
        db_session.query(Conversation).filter_by(lead_id=lead.id, channel="whatsapp").one()
    )
    messages = db_session.query(Message).filter_by(conversation_id=conversation.id).all()
    assert any(message.direction == "inbound" for message in messages)
    replies = [message for message in messages if message.direction == "outbound"]
    assert replies
    assert all(message.touchpoint_id is not None for message in replies)


def test_delivery_status_updates_timestamp_and_never_regresses(db_session):
    lead = Lead(crm_lead_id=f"WA-STATUS-{uuid.uuid4()}", full_name="WhatsApp status test")
    db_session.add(lead)
    db_session.flush()
    touchpoint = Touchpoint(
        lead_id=lead.id,
        channel="whatsapp",
        direction="outbound",
        provider="whatsapp_cloud",
        provider_message_id=f"wamid-status-{uuid.uuid4()}",
        status="sent",
    )
    db_session.add(touchpoint)
    db_session.flush()
    sent_at = datetime.now(UTC) - timedelta(minutes=2)
    delivered_at = sent_at + timedelta(minutes=1)
    touchpoint.sent_at = sent_at

    read = WhatsAppWebhookEvent(
        business_account_id="test-waba",
        phone_number_id="test-phone",
        event_key="read-event",
        event_type="message_status",
        provider_message_id=touchpoint.provider_message_id,
        payload={"status": "read", "timestamp": delivered_at.isoformat()},
    )
    db_session.add(read)
    db_session.flush()
    process_event(db_session, read, settings=None)
    assert touchpoint.status == "read"
    assert touchpoint.read_at == delivered_at

    older_delivery = WhatsAppWebhookEvent(
        business_account_id="test-waba",
        phone_number_id="test-phone",
        event_key="delivered-event",
        event_type="message_status",
        provider_message_id=touchpoint.provider_message_id,
        payload={"status": "delivered", "timestamp": sent_at.isoformat()},
    )
    db_session.add(older_delivery)
    db_session.flush()
    process_event(db_session, older_delivery, settings=None)
    assert touchpoint.status == "read"
    assert touchpoint.delivered_at == sent_at


def test_outbound_uses_fake_transport_only_when_the_window_is_open(db_session):
    lead = Lead(
        crm_lead_id=f"WA-OUTBOUND-{uuid.uuid4()}",
        full_name="WhatsApp outbound test",
        phone_e164="+919876543210",
    )
    db_session.add(lead)
    db_session.flush()
    conversation = Conversation(
        lead_id=lead.id,
        channel="whatsapp",
        status="open",
        agent_state={},
        service_window_ends_at=datetime.now(UTC) + timedelta(hours=1),
    )
    db_session.add(conversation)
    db_session.flush()
    touchpoint = Touchpoint(
        lead_id=lead.id,
        channel="whatsapp",
        direction="outbound",
        provider="whatsapp_cloud",
        status="queued",
    )
    db_session.add(touchpoint)
    db_session.flush()
    db_session.add(
        Message(
            conversation_id=conversation.id,
            lead_id=lead.id,
            touchpoint_id=touchpoint.id,
            direction="outbound",
            sender="agent",
            content_type="text",
            content="A test question",
        )
    )
    db_session.flush()

    transport = FakeWhatsAppTransport()
    assert process_outbound(db_session, transport, settings=None) == 1
    assert len(transport.sent) == 1
    assert transport.sent[0].text == "A test question"
    assert touchpoint.provider_message_id.startswith("wamid.fake.")
    assert touchpoint.status == "sent"


def test_outbound_is_cancelled_after_the_service_window_closes(db_session):
    lead = Lead(
        crm_lead_id=f"WA-EXPIRED-{uuid.uuid4()}",
        full_name="WhatsApp expired window test",
        phone_e164="+919876543210",
    )
    db_session.add(lead)
    db_session.flush()
    conversation = Conversation(
        lead_id=lead.id,
        channel="whatsapp",
        status="open",
        agent_state={},
        service_window_ends_at=datetime.now(UTC) - timedelta(minutes=1),
    )
    db_session.add(conversation)
    db_session.flush()
    touchpoint = Touchpoint(
        lead_id=lead.id,
        channel="whatsapp",
        direction="outbound",
        provider="whatsapp_cloud",
        status="queued",
    )
    db_session.add(touchpoint)
    db_session.flush()
    db_session.add(
        Message(
            conversation_id=conversation.id,
            lead_id=lead.id,
            touchpoint_id=touchpoint.id,
            direction="outbound",
            sender="agent",
            content_type="text",
            content="A test question",
        )
    )
    db_session.flush()

    transport = FakeWhatsAppTransport()
    assert process_outbound(db_session, transport, settings=None) == 0
    assert transport.sent == []
    assert touchpoint.status == "cancelled"


def test_template_start_requires_consent_and_sends_only_through_fake_transport(db_session):
    lead = Lead(
        crm_lead_id=f"WA-TEMPLATE-{uuid.uuid4()}",
        full_name="WhatsApp template test",
        first_name="Asha",
        phone_e164="+919876543212",
    )
    db_session.add(lead)
    db_session.flush()
    db_session.add(
        ConsentRecord(
            lead_id=lead.id,
            channel="whatsapp",
            status="granted",
            source="test_fixture",
        )
    )
    template = MessageTemplate(
        code=f"wa_test_{uuid.uuid4().hex[:8]}",
        channel="whatsapp",
        language="en_US",
        body="Hello {{first_name}}",
        variables=["first_name"],
        provider_template_name="approved_test_template",
        approval_status="approved",
        is_active=True,
    )
    db_session.add(template)
    db_session.flush()
    settings = Settings(_env_file=None, app_env="test", ai_provider="fake", whatsapp_enabled=True)

    result = conversation_service.start(
        db_session,
        lead.id,
        settings=settings,
        channel="whatsapp",
        template_code=template.code,
    )
    touchpoint = db_session.query(Touchpoint).filter_by(lead_id=lead.id).one()
    assert result.created is True
    assert touchpoint.status == "queued"

    transport = FakeWhatsAppTransport()
    assert process_outbound(db_session, transport, settings=settings) == 1
    assert transport.sent[0].message_type == "template"
    assert transport.sent[0].template_name == "approved_test_template"
    assert transport.sent[0].components[0]["parameters"][0]["text"] == "Asha"

    no_consent = Lead(
        crm_lead_id=f"WA-NO-CONSENT-{uuid.uuid4()}",
        full_name="WhatsApp no consent test",
        phone_e164="+919876543213",
    )
    db_session.add(no_consent)
    db_session.flush()
    with pytest.raises(BadRequestError, match="consent must be recorded"):
        conversation_service.start(
            db_session,
            no_consent.id,
            settings=settings,
            channel="whatsapp",
            template_code=template.code,
        )


# ---------------------------------------------------------------------------------------
# WhatsApp fixes (Part A): safe sending, test numbers, buttons, unknown senders, errors
# ---------------------------------------------------------------------------------------
from sqlalchemy import select  # noqa: E402, I001

from app.integrations.whatsapp.errors import WhatsAppError  # noqa: E402
from app.services import whatsapp_service  # noqa: E402

SETTINGS = Settings(_env_file=None, app_env="test", ai_provider="fake", whatsapp_enabled=True)


def _number() -> str:
    return "+9170" + str(uuid.uuid4().int)[:8]


def _lead(db_session, **values) -> Lead:
    lead = Lead(crm_lead_id=f"WA-FIX-{uuid.uuid4()}", full_name="WhatsApp fix test", **values)
    db_session.add(lead)
    db_session.flush()
    return lead


def _queued(db_session, *, text="A test question", quick=None, lead=None, **touch):
    lead = lead or _lead(db_session, phone_e164=_number())
    conversation = Conversation(
        lead_id=lead.id,
        channel="whatsapp",
        status="open",
        agent_state={},
        service_window_ends_at=datetime.now(UTC) + timedelta(hours=1),
    )
    db_session.add(conversation)
    db_session.flush()
    touchpoint = Touchpoint(
        lead_id=lead.id,
        channel="whatsapp",
        direction="outbound",
        provider="whatsapp_cloud",
        status="queued",
        **touch,
    )
    db_session.add(touchpoint)
    db_session.flush()
    message = Message(
        conversation_id=conversation.id,
        lead_id=lead.id,
        touchpoint_id=touchpoint.id,
        direction="outbound",
        sender="agent",
        content_type="text",
        content=text,
        payload={"quick_replies": quick} if quick else None,
    )
    db_session.add(message)
    db_session.flush()
    return lead, conversation, touchpoint, message


def _incoming(db_session, number: str, text: str, **payload) -> WhatsAppWebhookEvent:
    event = WhatsAppWebhookEvent(
        business_account_id="test-waba",
        phone_number_id="test-phone",
        event_key=f"in:{uuid.uuid4()}",
        event_type="incoming_message",
        provider_message_id=f"wamid-fix-{uuid.uuid4()}",
        payload={
            "from_number": number.lstrip("+"),
            "timestamp": datetime.now(UTC).isoformat(),
            "message_type": "text",
            "text": text,
            "quick_reply_id": None,
            **payload,
        },
    )
    db_session.add(event)
    db_session.flush()
    return event


class SpyTransport(FakeWhatsAppTransport):
    """Reads the touchpoint's saved status at the moment the provider is called."""

    def __init__(self, session, touchpoint_id, **kw):
        super().__init__(**kw)
        self.session = session
        self.touchpoint_id = touchpoint_id
        self.status_at_call: list[str] = []

    def send_text(self, recipient, body):
        status = self.session.scalar(
            select(Touchpoint.status).where(Touchpoint.id == self.touchpoint_id)
        )
        self.status_at_call.append(status)
        return super().send_text(recipient, body)


class ByRecipient(FakeWhatsAppTransport):
    """Fails the send for chosen numbers (each test lead has its own number)."""

    def __init__(self, failures, **kw):
        super().__init__(**kw)
        self.failures = dict(failures)

    def send_text(self, recipient, body):
        if recipient in self.failures:
            raise self.failures.pop(recipient)
        return super().send_text(recipient, body)


def test_message_is_saved_as_sending_before_the_provider_call(db_session):
    lead, _c, touchpoint, _m = _queued(db_session)
    transport = SpyTransport(db_session, touchpoint.id)
    assert whatsapp_service.process_outbound(db_session, transport, settings=SETTINGS) >= 1
    assert "sending" in transport.status_at_call
    assert touchpoint.status == "sent" and touchpoint.claimed_at is not None
    assert any(m.recipient == lead.phone_e164 for m in transport.sent)


def test_a_crash_during_the_send_is_never_sent_again(db_session):
    lead, _c, touchpoint, _m = _queued(db_session)
    crashing = ByRecipient({lead.phone_e164: RuntimeError("worker crashed")})
    whatsapp_service.process_outbound(db_session, crashing, settings=SETTINGS)
    assert touchpoint.status == "failed"
    assert touchpoint.error.startswith("Delivery unknown")
    again = FakeWhatsAppTransport()
    whatsapp_service.process_outbound(db_session, again, settings=SETTINGS)
    assert all(m.recipient != lead.phone_e164 for m in again.sent)
    db_session.refresh(touchpoint)
    assert touchpoint.status == "failed"  # still failed: never picked up again


def test_timeout_is_delivery_unknown_and_not_retried(db_session):
    lead, _c, touchpoint, _m = _queued(db_session)
    timeout = WhatsAppError("timeout", "timed out; delivery is unknown", retryable=True)
    whatsapp_service.process_outbound(
        db_session, ByRecipient({lead.phone_e164: timeout}), settings=SETTINGS
    )
    assert touchpoint.status == "failed" and "Delivery unknown" in touchpoint.error


def test_rate_limit_is_queued_again_and_a_4xx_fails_and_not_allowed_cancels(db_session):
    lead1, _c1, limited, _m1 = _queued(db_session)
    lead2, _c2, rejected, _m2 = _queued(db_session)
    lead3, _c3, not_test, _m3 = _queued(db_session)
    transport = ByRecipient(
        {
            lead1.phone_e164: WhatsAppError("provider_error", "HTTP 429", status=429),
            lead2.phone_e164: WhatsAppError("provider_error", "HTTP 400", status=400),
            lead3.phone_e164: WhatsAppError("not_allowed", "only WHATSAPP_TEST_NUMBERS"),
        }
    )
    whatsapp_service.process_outbound(db_session, transport, settings=SETTINGS)
    assert limited.status == "queued" and limited.attempt_no == 2
    assert limited.scheduled_at > datetime.now(UTC)
    assert rejected.status == "failed" and rejected.error.startswith("Not sent")
    assert not_test.status == "cancelled" and "WHATSAPP_TEST_NUMBERS" in not_test.error


def test_stuck_sending_becomes_delivery_unknown(db_session):
    *_, touchpoint, _message = _queued(db_session)
    touchpoint.status = "sending"
    touchpoint.claimed_at = datetime.now(UTC) - timedelta(minutes=30)
    db_session.flush()
    assert whatsapp_service.sweep_stuck(db_session, settings=SETTINGS) >= 1
    assert touchpoint.status == "failed" and "will not be resent" in touchpoint.error


def test_old_queued_message_is_cancelled_not_sent_late(db_session):
    *_, touchpoint, _message = _queued(
        db_session, scheduled_at=datetime.now(UTC) - timedelta(minutes=30)
    )
    transport = FakeWhatsAppTransport()
    whatsapp_service.process_outbound(db_session, transport, settings=SETTINGS)
    assert touchpoint.status == "cancelled" and "not sent late" in touchpoint.error


def test_quick_replies_are_sent_as_buttons_or_numbers_and_a_number_reply_maps_back(db_session):
    lead, _c, buttons, _m = _queued(db_session, text="Still interested?", quick=["Yes", "No"])
    transport = FakeWhatsAppTransport()
    whatsapp_service.process_outbound(db_session, transport, settings=SETTINGS)
    sent = [m for m in transport.sent if m.recipient == lead.phone_e164]
    assert sent[-1].message_type == "interactive"
    assert sent[-1].interactive["type"] == "button"
    assert buttons.status == "sent"

    long = ["Programme and specialisation known", "Only the course type", "Not sure yet"]
    lead2, conversation, _t, message = _queued(db_session, text="How clear?", quick=long)
    transport = FakeWhatsAppTransport()
    whatsapp_service.process_outbound(db_session, transport, settings=SETTINGS)
    sent = [m for m in transport.sent if m.recipient == lead2.phone_e164]
    assert sent[-1].message_type == "text" and "2. Only the course type" in sent[-1].text
    assert message.payload["whatsapp"]["numbered"] == long

    event = _incoming(db_session, lead2.phone_e164, "2")
    whatsapp_service.process_event(db_session, event, settings=SETTINGS)
    assert event.processing_status == "processed", event.last_error
    inbound = db_session.get(Message, event.message_id)
    assert inbound.content == "Only the course type" and inbound.content_type == "button"
    assert inbound.conversation_id == conversation.id


def test_first_time_whatsapp_sender_becomes_a_real_lead_and_is_qualified(db_session):
    number = _number()
    event = _incoming(db_session, number, "Hi, I saw your ad")
    whatsapp_service.process_event(db_session, event, settings=SETTINGS)
    assert event.processing_status == "processed", event.last_error
    lead = db_session.get(Lead, event.lead_id)
    assert lead is not None and lead.phone_e164 == number
    assert lead.lead_source == "whatsapp"
    assert lead.id in [m.lead_id for m in db_session.scalars(select(Message)).all()]
    assert "text" not in event.payload


def test_two_leads_with_the_number_is_ambiguous(db_session):
    number = _number()
    _lead(db_session, phone_e164=number)
    _lead(db_session, alt_phone_e164=number)
    event = _incoming(db_session, number, "hello")
    whatsapp_service.process_event(db_session, event, settings=SETTINGS)
    assert event.last_error.startswith("ambiguous_sender: 2 leads")


def test_only_the_exact_number_matches(db_session):
    number = _number()
    _lead(db_session, phone_e164=number)
    event = _incoming(db_session, number[3:], "hello")  # same ending, different number
    whatsapp_service.process_event(db_session, event, settings=SETTINGS)
    assert event.processing_status == "processed"
    assert event.lead_id != db_session.scalar(select(Lead.id).where(Lead.phone_e164 == number))


def test_opted_out_lead_is_saved_without_a_reply(db_session):
    number = _number()
    lead = _lead(db_session, phone_e164=number, do_not_contact=True)
    event = _incoming(db_session, number, "hi again")
    whatsapp_service.process_event(db_session, event, settings=SETTINGS)
    assert event.processing_status == "processed"
    saved = db_session.get(Message, event.message_id)
    assert saved.content == "hi again" and saved.direction == "inbound"
    replies = db_session.scalars(
        select(Message).where(Message.lead_id == lead.id, Message.direction == "outbound")
    ).all()
    assert replies == []
    assert event.payload.get("outcome") == "saved_no_reply_opted_out"


def test_after_a_closed_chat_a_new_chat_starts(db_session):
    number = _number()
    lead = _lead(db_session, phone_e164=number)
    closed = Conversation(lead_id=lead.id, channel="whatsapp", status="closed", agent_state={})
    db_session.add(closed)
    db_session.flush()
    event = _incoming(db_session, number, "Hi, I am interested again")
    whatsapp_service.process_event(db_session, event, settings=SETTINGS)
    assert event.processing_status == "processed", event.last_error
    inbound = db_session.get(Message, event.message_id)
    assert inbound.conversation_id != closed.id


def test_a_refused_message_is_not_retried(db_session, monkeypatch):
    number = _number()
    _lead(db_session, phone_e164=number)

    def refuse(*args, **kwargs):
        raise BadRequestError("The message is empty.")

    monkeypatch.setattr(conversation_service, "post_message", refuse)
    event = _incoming(db_session, number, "x")
    whatsapp_service.process_event(db_session, event, settings=SETTINGS)
    assert event.processing_status == "failed"
    assert event.last_error == "conversation_refused: The message is empty."
    assert "text" not in event.payload and "from_number" not in event.payload


def test_review_rows_lose_text_and_number_after_the_review_days(db_session):
    number = _number()
    _lead(db_session, phone_e164=number)
    _lead(db_session, alt_phone_e164=number)
    event = _incoming(db_session, number, "old message")
    whatsapp_service.process_event(db_session, event, settings=SETTINGS)
    event.received_at = datetime.now(UTC) - timedelta(days=8)
    db_session.flush()
    assert whatsapp_service.purge_review(db_session, settings=SETTINGS) >= 1
    assert "text" not in event.payload and "from_number" not in event.payload
    with pytest.raises(BadRequestError, match="already removed"):
        whatsapp_service.retry_event(db_session, event.id)


def test_first_time_whatsapp_contacts_do_not_enter_the_unknown_sender_review_queue(
    api_client, auth_headers, db_session
):
    event = _incoming(db_session, _number(), "who is this")
    whatsapp_service.process_event(db_session, event, settings=SETTINGS)
    db_session.flush()
    manager = auth_headers("manager")
    listed = api_client.get("/api/v1/whatsapp/review", headers=manager)
    assert listed.status_code == 200, listed.text
    assert event.id not in [r["id"] for r in listed.json()]
    counsellor = auth_headers("counsellor")
    assert api_client.get("/api/v1/whatsapp/review", headers=counsellor).status_code == 403
