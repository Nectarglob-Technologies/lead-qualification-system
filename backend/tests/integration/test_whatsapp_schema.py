"""Database uniqueness/deduplication checks for migration 0004.

The tests are skipped until the migration has been manually applied. Every insert is inside
the shared rollback fixture, so the existing database is unchanged after each test.
"""

from __future__ import annotations

import uuid

import pytest

pytest.importorskip("sqlalchemy")

from sqlalchemy import text  # noqa: E402
from sqlalchemy.exc import IntegrityError  # noqa: E402

from app.models import Lead, Touchpoint, WhatsAppIdentity, WhatsAppWebhookEvent  # noqa: E402

pytestmark = pytest.mark.integration


@pytest.fixture(autouse=True)
def require_whatsapp_migration(db_session):
    present = db_session.execute(text("SELECT to_regclass('lq.whatsapp_identity')")).scalar()
    if present is None:
        pytest.skip("apply migration 0004 to run WhatsApp database constraint tests")


def _lead(session) -> Lead:
    lead = Lead(crm_lead_id=f"WA-DB-TEST-{uuid.uuid4()}", full_name="WhatsApp DB test")
    session.add(lead)
    session.flush()
    return lead


def _integrity_error(session, item) -> None:
    with pytest.raises(IntegrityError), session.begin_nested():
        session.add(item)
        session.flush()


def test_identity_uniqueness_is_scoped_to_business_account(db_session):
    lead = _lead(db_session)
    db_session.add(
        WhatsAppIdentity(
            lead_id=lead.id,
            business_account_id="waba-test-a",
            whatsapp_user_id="bsuid-test-1",
        )
    )
    db_session.flush()

    _integrity_error(
        db_session,
        WhatsAppIdentity(
            lead_id=lead.id,
            business_account_id="waba-test-a",
            whatsapp_user_id="bsuid-test-1",
        ),
    )
    db_session.add(
        WhatsAppIdentity(
            lead_id=lead.id,
            business_account_id="waba-test-b",
            whatsapp_user_id="bsuid-test-1",
        )
    )
    db_session.flush()


def test_webhook_event_deduplication_uses_account_and_event_key(db_session):
    base = {
        "business_account_id": "waba-test-a",
        "phone_number_id": "phone-test",
        "event_key": "incoming:wamid-test-1",
        "event_type": "incoming_message",
        "provider_message_id": "wamid-test-1",
        "payload": {"text": "test"},
    }
    db_session.add(WhatsAppWebhookEvent(**base))
    db_session.flush()

    _integrity_error(db_session, WhatsAppWebhookEvent(**base))
    db_session.add(WhatsAppWebhookEvent(**{**base, "business_account_id": "waba-test-b"}))
    db_session.flush()


def test_touchpoint_provider_message_id_is_unique_only_for_whatsapp_cloud(db_session):
    lead = _lead(db_session)
    shared = {
        "lead_id": lead.id,
        "channel": "whatsapp",
        "direction": "outbound",
        "provider": "whatsapp_cloud",
        "provider_message_id": "wamid-touchpoint-test",
    }
    db_session.add(Touchpoint(**shared))
    db_session.flush()

    _integrity_error(db_session, Touchpoint(**shared))
    db_session.add(Touchpoint(**{**shared, "provider": "other_provider"}))
    db_session.add(Touchpoint(**{**shared, "provider_message_id": None}))
    db_session.add(Touchpoint(**{**shared, "provider_message_id": None}))
    db_session.flush()
