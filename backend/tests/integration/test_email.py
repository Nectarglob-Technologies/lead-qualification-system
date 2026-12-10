"""Email Phase A against your real database (rolled back), with the in-memory Outlook fake.

Needs migration 0006. Nothing reaches Microsoft: every test uses FakeMailClient.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest

pytest.importorskip("sqlalchemy")

from pydantic import SecretStr  # noqa: E402
from sqlalchemy import select, text  # noqa: E402

from app.core.config import Settings, get_settings  # noqa: E402
from app.core.errors import BadRequestError, NotFoundError  # noqa: E402
from app.integrations.email import links  # noqa: E402
from app.integrations.email.errors import EmailError  # noqa: E402
from app.integrations.email.fake import FakeMailClient  # noqa: E402
from app.integrations.whatsapp.fake import FakeWhatsAppTransport  # noqa: E402
from app.models import (  # noqa: E402
    ConsentRecord,
    EmailEvent,
    Lead,
    LeadContactCheck,
    MailboxSync,
    Message,
    MessageTemplate,
    Touchpoint,
    WhatsAppWebhookEvent,
)
from app.services import email_service, lead_cleaning, whatsapp_service  # noqa: E402

pytestmark = pytest.mark.integration
SECRET = "l" * 40


@pytest.fixture(autouse=True)
def require_email_migration(db_session):
    if db_session.execute(text("SELECT to_regclass('lq.email_event')")).scalar() is None:
        pytest.skip("apply migration 0006 to run the email tests")


def email_settings(**overrides) -> Settings:
    values = {
        "email_enabled": True,
        "email_live_send_enabled": False,
        "graph_tenant_id": "tenant",
        "graph_client_id": "client",
        "graph_client_secret": SecretStr("not-a-real-secret"),
        "email_mailbox": f"test-{uuid.uuid4().hex[:8]}@yangpoo.test",
        "email_link_secret": SecretStr(SECRET),
        "email_read_folder": "LQA",
        "email_subject_tag": "Yangpoo",
        "whatsapp_display_number": "+919876543210",
        "email_daily_limit": 10000,
        "email_max_queue_minutes": 60,
        "email_sending_timeout_minutes": 10,
        "email_click_grace_seconds": 60,
        "login_rate_limit_per_minute": 10_000,
    }
    values.update(overrides)
    return get_settings().model_copy(update=values)


SETTINGS = email_settings()


def _lead(db_session, *, consent="granted", **values) -> Lead:
    lead = Lead(
        crm_lead_id=values.pop("crm_lead_id", f"EMAIL-TEST-{uuid.uuid4()}"),
        full_name="Asha Rao",
        course_enquired=values.pop("course_enquired", "Online MBA"),
        first_name="Asha",
        email=values.pop("email", f"asha-{uuid.uuid4().hex[:8]}@example.com"),
        **values,
    )
    db_session.add(lead)
    db_session.flush()
    if consent:
        db_session.add(
            ConsentRecord(lead_id=lead.id, channel="email", status=consent, source="test_fixture")
        )
        db_session.flush()
    return lead


def _template(db_session, **values) -> MessageTemplate:
    template = MessageTemplate(
        code=values.pop("code", f"invite_{uuid.uuid4().hex[:8]}"),
        channel="email",
        language="en",
        subject="Your {{programme}} enquiry",
        body="Hi {{first_name}},\n\nThanks for your enquiry.\n\n{{chat_link}}\n\nRegards",
        variables=["first_name", "programme", "chat_link"],
        approval_status=values.pop("approval_status", "approved"),
        is_active=True,
        **values,
    )
    db_session.add(template)
    db_session.flush()
    return template


def _queued(db_session, **lead_values):
    lead = _lead(db_session, **lead_values)
    template = _template(db_session)
    queued = email_service.queue_invitation(db_session, lead.id, template.code, settings=SETTINGS)
    return lead, template, queued


def _send(db_session, client=None, settings=SETTINGS):
    client = client or FakeMailClient()
    email_service.process_outbound(db_session, client, settings=settings)
    return client


# ---------------------------------------------------------------------------------------
# Queueing
# ---------------------------------------------------------------------------------------
def test_queue_renders_with_ref_and_signed_links_and_sends_nothing(db_session):
    lead, _template_row, queued = _queued(db_session)
    payload = queued.message.payload
    assert queued.touchpoint.status == "queued" and queued.touchpoint.provider == "graph_email"
    assert payload["ref"] == links.ref_code(SECRET, lead.id)
    assert payload["email"]["subject"] == f"[Yangpoo #{payload['ref']}] Your Online MBA enquiry"
    assert payload["links"][0].startswith("https://wa.me/919876543210?text=")
    assert f"ref%20{payload['ref']}" in payload["links"][0]
    assert "/e/u/" in payload["email"]["html"] and "/e/c/" in payload["email"]["html"]
    assert "wa.me" not in payload["email"]["html"]  # the button goes through our click link
    assert "Chat on WhatsApp: https://wa.me/" in queued.message.content


@pytest.mark.parametrize(
    ("lead_values", "message"),
    [
        ({"consent": None}, "Email consent is not recorded"),
        ({"consent": "withdrawn"}, "Email consent was withdrawn"),
        ({"email": None}, "no email address"),
        ({"do_not_contact": True}, "asked not to be contacted"),
        ({"crm_lead_id": f"CONSOLE-{uuid.uuid4()}", "lead_source": "test_console"}, "Test console"),
    ],
)
def test_queue_refuses_with_a_clear_reason(db_session, lead_values, message):
    lead = _lead(db_session, **lead_values)
    template = _template(db_session)
    with pytest.raises(BadRequestError, match=message):
        email_service.queue_invitation(db_session, lead.id, template.code, settings=SETTINGS)


def test_queue_refuses_invalid_address_unapproved_template_and_settings(db_session):
    lead = _lead(db_session)
    db_session.add(LeadContactCheck(lead_id=lead.id, email_valid=False))
    db_session.flush()
    template = _template(db_session)
    with pytest.raises(BadRequestError, match="marked invalid"):
        email_service.queue_invitation(db_session, lead.id, template.code, settings=SETTINGS)
    other = _lead(db_session)
    draft = _template(db_session, approval_status="draft")
    with pytest.raises(BadRequestError, match="No approved, active email template"):
        email_service.queue_invitation(db_session, other.id, draft.code, settings=SETTINGS)
    with pytest.raises(BadRequestError, match="Email is disabled"):
        email_service.queue_invitation(
            db_session, other.id, template.code, settings=email_settings(email_enabled=False)
        )
    with pytest.raises(BadRequestError, match="WHATSAPP_DISPLAY_NUMBER"):
        email_service.queue_invitation(
            db_session, other.id, template.code, settings=email_settings(whatsapp_display_number="")
        )


def test_the_same_invitation_twice_in_a_day_is_refused(db_session):
    lead, template, _queued_email = _queued(db_session)
    with pytest.raises(BadRequestError, match="already sent to this lead in the last 24 hours"):
        email_service.queue_invitation(db_session, lead.id, template.code, settings=SETTINGS)


# ---------------------------------------------------------------------------------------
# Sending: never twice
# ---------------------------------------------------------------------------------------
def test_send_creates_draft_then_sends_and_keeps_the_ids(db_session):
    lead, _t, queued = _queued(db_session)
    client = _send(db_session)
    mine = [s for s in client.sent if s.to == lead.email]
    assert len(mine) == 1 and mine[0].subject.startswith("[Yangpoo #")
    touchpoint = db_session.get(Touchpoint, queued.touchpoint.id)
    assert touchpoint.status == "sent" and touchpoint.sent_at is not None
    message = db_session.get(Message, queued.message.id)
    assert message.payload["graph"]["draft_id"] == mine[0].draft_id
    assert touchpoint.provider_message_id.startswith("<fake-")
    again = _send(db_session)
    assert all(s.to != lead.email for s in again.sent)


class Spy(FakeMailClient):
    def __init__(self, session, touchpoint_id):
        super().__init__()
        self.session = session
        self.touchpoint_id = touchpoint_id
        self.status_at_draft = None

    def create_draft(self, to, subject, html):
        self.status_at_draft = self.session.scalar(
            select(Touchpoint.status).where(Touchpoint.id == self.touchpoint_id)
        )
        return super().create_draft(to, subject, html)


def test_email_is_saved_as_sending_before_microsoft_is_called(db_session):
    _lead_row, _t, queued = _queued(db_session)
    spy = Spy(db_session, queued.touchpoint.id)
    _send(db_session, spy)
    assert spy.status_at_draft == "sending"


class FailFor(FakeMailClient):
    def __init__(self, to, *, draft=None, send=None):
        super().__init__()
        self.to, self.draft_error, self.send_error = to, draft, send

    def create_draft(self, to, subject, html):
        if to == self.to and self.draft_error:
            raise self.draft_error
        return super().create_draft(to, subject, html)

    def send_draft(self, draft_id, to):
        if to == self.to and self.send_error:
            raise self.send_error
        return super().send_draft(draft_id, to)


def test_a_failure_on_send_is_delivery_unknown_and_never_resent(db_session):
    lead, _t, queued = _queued(db_session)
    _send(db_session, FailFor(lead.email, send=RuntimeError("worker crashed")))
    touchpoint = db_session.get(Touchpoint, queued.touchpoint.id)
    assert touchpoint.status == "failed" and touchpoint.error.startswith("Delivery unknown")
    again = _send(db_session)
    assert all(s.to != lead.email for s in again.sent)
    timeout = EmailError("timeout", "Microsoft Graph timed out", retryable=True)
    lead2, _t2, queued2 = _queued(db_session)
    _send(db_session, FailFor(lead2.email, send=timeout))
    assert db_session.get(Touchpoint, queued2.touchpoint.id).error.startswith("Delivery unknown")


def test_a_failure_while_creating_the_draft_is_not_sent(db_session):
    lead, _t, queued = _queued(db_session)
    _send(db_session, FailFor(lead.email, draft=EmailError("draft_failed", "Draft not created")))
    touchpoint = db_session.get(Touchpoint, queued.touchpoint.id)
    assert touchpoint.status == "failed" and touchpoint.error.startswith("Not sent")


def test_not_a_test_recipient_is_cancelled(db_session):
    lead, _t, queued = _queued(db_session)
    refused = EmailError("not_allowed", "Emails go only to EMAIL_TEST_RECIPIENTS")
    _send(db_session, FailFor(lead.email, draft=refused))
    touchpoint = db_session.get(Touchpoint, queued.touchpoint.id)
    assert touchpoint.status == "cancelled" and "EMAIL_TEST_RECIPIENTS" in touchpoint.error


def test_stuck_sending_becomes_delivery_unknown(db_session):
    _lead_row, _t, queued = _queued(db_session)
    queued.touchpoint.status = "sending"
    queued.touchpoint.claimed_at = datetime.now(UTC) - timedelta(minutes=30)
    db_session.flush()
    assert email_service.sweep_stuck(db_session, settings=SETTINGS) >= 1
    assert queued.touchpoint.status == "failed" and "not be resent" in queued.touchpoint.error


def test_old_queued_email_is_cancelled_and_the_daily_limit_holds_the_rest(db_session):
    _lead_row, _t, late = _queued(db_session)
    late.touchpoint.scheduled_at = datetime.now(UTC) - timedelta(hours=2)
    db_session.flush()
    _send(db_session)
    assert db_session.get(Touchpoint, late.touchpoint.id).status == "cancelled"

    lead, _t2, held = _queued(db_session)
    used = email_service.sent_last_24h(db_session, datetime.now(UTC))
    client = _send(db_session, settings=email_settings(email_daily_limit=max(1, used)))
    touchpoint = db_session.get(Touchpoint, held.touchpoint.id)
    if used >= 1:
        assert touchpoint.status == "queued" and "Daily limit" in touchpoint.error
        assert all(s.to != lead.email for s in client.sent)


# ---------------------------------------------------------------------------------------
# Clicks, opens, unsubscribe
# ---------------------------------------------------------------------------------------
def _token(touchpoint_id, kind, index=0):
    return links.make_token(SECRET, touchpoint_id, kind, index)


def test_clicks_redirect_and_count_only_after_the_first_minute_and_not_for_bots(db_session):
    lead, _t, queued = _queued(db_session)
    _send(db_session)
    token = _token(queued.touchpoint.id, "click")
    target = email_service.record_click(db_session, token, settings=SETTINGS, user_agent="Mozilla")
    assert target.startswith("https://wa.me/919876543210")
    assert email_service.email_clicks(db_session, lead.id) == 0  # within the first minute
    touchpoint = db_session.get(Touchpoint, queued.touchpoint.id)
    touchpoint.sent_at = datetime.now(UTC) - timedelta(minutes=10)
    db_session.flush()
    email_service.record_click(db_session, token, settings=SETTINGS, user_agent="Mozilla/5.0")
    email_service.record_click(
        db_session, token, settings=SETTINGS, user_agent="Microsoft-SafeLinks/1.0"
    )
    assert email_service.email_clicks(db_session, lead.id) == 1
    assert touchpoint.status == "clicked"
    with pytest.raises(NotFoundError):
        email_service.record_click(db_session, token + "x", settings=SETTINGS)
    with pytest.raises(NotFoundError):
        email_service.record_click(db_session, _token(queued.touchpoint.id, "click", 5),
                                   settings=SETTINGS)  # fmt: skip


def test_opens_are_recorded_once_an_hour_and_never_scored(db_session):
    lead, _t, queued = _queued(db_session)
    token = _token(queued.touchpoint.id, "open")
    email_service.record_open(db_session, token, settings=SETTINGS)
    email_service.record_open(db_session, token, settings=SETTINGS)
    rows = db_session.scalars(
        select(EmailEvent).where(EmailEvent.lead_id == lead.id, EmailEvent.kind == "open")
    ).all()
    assert len(rows) == 1 and rows[0].counted is False


def test_unsubscribe_needs_the_confirm_button_and_is_email_only(db_session):
    lead, _t, queued = _queued(db_session, phone_e164="+9170" + str(uuid.uuid4().int)[:8])
    token = _token(queued.touchpoint.id, "unsubscribe")
    view = email_service.unsubscribe_view(db_session, token, settings=SETTINGS)
    assert view.already is False and "***@example.com" in view.masked_email
    assert email_service._latest_consent(db_session, lead.id) == "granted"  # opening: no change

    done = email_service.confirm_unsubscribe(db_session, token, settings=SETTINGS)
    assert done.already is True
    assert email_service._latest_consent(db_session, lead.id) == "withdrawn"
    assert db_session.get(Touchpoint, queued.touchpoint.id).status == "cancelled"
    assert lead_cleaning.suppressed(db_session, lead) is None  # WhatsApp is not stopped
    assert lead.do_not_contact is False
    email_service.confirm_unsubscribe(db_session, token, settings=SETTINGS)  # idempotent
    consents = db_session.scalars(
        select(ConsentRecord).where(
            ConsentRecord.lead_id == lead.id, ConsentRecord.source == "email_unsubscribe"
        )
    ).all()
    assert len(consents) == 1
    with pytest.raises(BadRequestError, match="withdrawn"):
        email_service.queue_invitation(
            db_session, lead.id, _template(db_session).code, settings=SETTINGS
        )


# ---------------------------------------------------------------------------------------
# The LQA folder
# ---------------------------------------------------------------------------------------
def _mail(id_, subject, sender, preview=""):
    return {
        "id": id_,
        "subject": subject,
        "from": {"emailAddress": {"address": sender, "name": "x"}},
        "receivedDateTime": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        "conversationId": "conv",
        "internetMessageId": f"<{id_}@x>",
        "bodyPreview": preview,
    }


def test_only_the_lqa_folder_is_read_and_only_our_emails_are_used(db_session):
    lead, _t, queued = _queued(db_session)
    _send(db_session)
    ref = queued.message.payload["ref"]
    client = FakeMailClient()
    reply_id, bounce_id, other_id = (f"m-{uuid.uuid4().hex[:8]}" for _ in range(3))
    client.inbox = [
        _mail(other_id, "Lunch on Friday?", "colleague@yangpoo.com", "private text"),
        _mail(reply_id, f"RE: [Yangpoo #{ref}] Your enquiry", lead.email),
        _mail(bounce_id, f"Undeliverable: [Yangpoo #{ref}] Your enquiry", "postmaster@x.com"),
    ]
    client.texts[reply_id] = "Yes, EMI works for me.\nFrom: Yangpoo\n> old"
    result = email_service.check_mailbox(db_session, client, settings=SETTINGS)
    assert (result.read, result.replies, result.bounces, result.skipped) == (3, 1, 1, 1)
    assert client.read_folders == ["folder-lqa"]  # nothing else was read
    keys = set(
        db_session.scalars(select(EmailEvent.event_key).where(EmailEvent.lead_id == lead.id))
    )
    assert {f"msg:{reply_id}", f"msg:{bounce_id}"} <= keys
    assert (
        db_session.scalar(select(EmailEvent.id).where(EmailEvent.provider_message_id == other_id))
        is None
    )  # the private email left no trace
    reply = db_session.scalars(
        select(Message).where(Message.lead_id == lead.id, Message.direction == "inbound")
    ).one()
    assert reply.content == "Yes, EMI works for me."
    assert db_session.get(LeadContactCheck, lead.id).email_valid is False
    state = db_session.get(MailboxSync, (SETTINGS.email_mailbox.lower(), "LQA"))
    assert state.delta_link == "fake-delta:3" and state.last_error is None

    second = email_service.check_mailbox(db_session, client, settings=SETTINGS)
    assert second.read == 0  # from where the last check stopped


def test_a_missing_lqa_folder_is_reported_and_nothing_is_read(db_session):
    client = FakeMailClient(folders={"Inbox": "inbox"})
    settings = email_settings()
    with pytest.raises(EmailError, match="No folder called 'LQA'"):
        email_service.check_mailbox(db_session, client, settings=settings)
    assert client.read_folders == []
    state = db_session.get(MailboxSync, (settings.email_mailbox.lower(), "LQA"))
    assert "No folder" in state.last_error


# ---------------------------------------------------------------------------------------
# WhatsApp: the button's reference code (only used when the number is unknown)
# ---------------------------------------------------------------------------------------
WA_SETTINGS = Settings(_env_file=None, app_env="test", ai_provider="fake", whatsapp_enabled=True)


def _new_number() -> str:
    return "+9170" + str(uuid.uuid4().int)[:8]


def _whatsapp_in(db_session, number: str, text: str) -> WhatsAppWebhookEvent:
    event = WhatsAppWebhookEvent(
        business_account_id="test-waba",
        phone_number_id="test-phone",
        event_key=f"in:{uuid.uuid4()}",
        event_type="incoming_message",
        provider_message_id=f"wamid-ref-{uuid.uuid4()}",
        payload={
            "from_number": number.lstrip("+"),
            "timestamp": datetime.now(UTC).isoformat(),
            "message_type": "text",
            "text": text,
            "quick_reply_id": None,
        },
    )
    db_session.add(event)
    db_session.flush()
    whatsapp_service.process_event(db_session, event, settings=WA_SETTINGS)
    assert event.processing_status == "processed", event.last_error
    return event


def _sent_to(db_session) -> list[str]:
    transport = FakeWhatsAppTransport()
    whatsapp_service.process_outbound(db_session, transport, settings=None)
    return [sent.recipient.lstrip("+") for sent in transport.sent]


def test_whatsapp_from_an_unknown_number_with_the_ref_finds_the_lead(db_session):
    lead, _t, queued = _queued(db_session)  # an email-only lead
    ref = queued.message.payload["ref"]
    number = _new_number()
    event = _whatsapp_in(db_session, number, f"Hi, I'm interested (ref {ref})")
    assert event.lead_id == lead.id
    # No phone before: the number becomes the main phone, so replies can reach it
    assert lead.phone_e164 == number
    assert lead.alt_phone_e164 is None


def test_the_reply_to_an_email_only_lead_reaches_the_number_it_wrote_from(db_session):
    lead, _t, queued = _queued(db_session)
    number = _new_number()
    _whatsapp_in(db_session, number, f"Hi (ref {queued.message.payload['ref']})")
    sent = _sent_to(db_session)
    assert sent and set(sent) == {number.lstrip("+")}


def test_a_lead_with_a_phone_keeps_it_and_takes_the_new_number_as_second(db_session):
    crm_phone = _new_number()
    lead, _t, queued = _queued(db_session, phone_e164=crm_phone)
    number = _new_number()
    event = _whatsapp_in(db_session, number, f"Hi (ref {queued.message.payload['ref']})")
    assert event.lead_id == lead.id
    assert lead.phone_e164 == crm_phone
    assert lead.alt_phone_e164 == number


def test_a_lead_with_only_a_second_number_is_still_answered_on_it(db_session):
    # Saved by the earlier version: the chat-link number went to the second phone only
    number = _new_number()
    lead = _lead(db_session, alt_phone_e164=number)
    event = _whatsapp_in(db_session, number, "Hi")
    assert event.lead_id == lead.id and lead.phone_e164 is None
    sent = _sent_to(db_session)
    assert sent and set(sent) == {number.lstrip("+")}


# ---------------------------------------------------------------------------------------
# API and public pages
# ---------------------------------------------------------------------------------------
def test_invitation_api_is_for_admins_and_managers(api_client, auth_headers, db_session):
    api_client.app.state.settings = SETTINGS
    lead = _lead(db_session)
    template = _template(db_session)
    body = {"template_code": template.code}
    url = f"/api/v1/leads/{lead.id}/email-invitation"
    assert api_client.post(url, json=body, headers=auth_headers("counsellor")).status_code == 403
    made = api_client.post(url, json=body, headers=auth_headers("manager"))
    assert made.status_code == 201, made.text
    assert made.json()["status"] == "queued" and made.json()["to"] == lead.email
    status = api_client.get("/api/v1/email/status", headers=auth_headers("admin"))
    assert status.status_code == 200 and status.json()["folder"] == "LQA"


def test_public_link_pages(api_client, db_session):
    api_client.app.state.settings = SETTINGS
    lead, _t, queued = _queued(db_session)
    unsubscribe = _token(queued.touchpoint.id, "unsubscribe")
    page = api_client.get(f"/e/u/{unsubscribe}")
    assert page.status_code == 200 and "Confirm unsubscribe" in page.text
    assert email_service._latest_consent(db_session, lead.id) == "granted"
    done = api_client.post(f"/e/u/{unsubscribe}")
    assert done.status_code == 200 and "You are unsubscribed" in done.text
    click = api_client.get(f"/e/c/{_token(queued.touchpoint.id, 'click')}", follow_redirects=False)
    assert click.status_code == 302 and click.headers["location"].startswith("https://wa.me/")
    assert api_client.get("/e/u/not-a-token").status_code == 404
    pixel = api_client.get(f"/e/o/{_token(queued.touchpoint.id, 'open')}")
    assert pixel.headers["content-type"] == "image/gif"
