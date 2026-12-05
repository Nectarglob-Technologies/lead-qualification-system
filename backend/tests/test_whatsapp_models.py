"""WhatsApp model constraints and indexes can be inspected without a database."""

import pytest

pytest.importorskip("sqlalchemy")

from sqlalchemy import UniqueConstraint  # noqa: E402

from app.models import Touchpoint, WhatsAppIdentity, WhatsAppWebhookEvent  # noqa: E402


def _unique_column_sets(table):
    return {
        tuple(column.name for column in constraint.columns)
        for constraint in table.constraints
        if isinstance(constraint, UniqueConstraint)
    }


def test_whatsapp_identity_is_unique_per_business_account():
    table = WhatsAppIdentity.__table__

    assert ("business_account_id", "whatsapp_user_id") in _unique_column_sets(table)
    assert next(iter(table.c.lead_id.foreign_keys)).target_fullname == "lq.lead.id"


def test_webhook_event_key_is_unique_per_business_account_for_deduplication():
    table = WhatsAppWebhookEvent.__table__

    assert ("business_account_id", "event_key") in _unique_column_sets(table)
    assert {"received_at", "processed_at", "next_attempt_at", "locked_until"} <= set(table.c.keys())
    assert {"processing_status", "attempt_count", "last_error"} <= set(table.c.keys())
    assert table.c.payload.nullable is False


def test_touchpoint_failure_timestamp_and_whatsapp_only_partial_unique_index():
    table = Touchpoint.__table__
    index = next(
        index for index in table.indexes if index.name == "ux_touchpoint_whatsapp_cloud_message_id"
    )

    assert "failed_at" in table.c
    assert index.unique is True
    assert [column.name for column in index.columns] == ["provider_message_id"]
    assert "provider = 'whatsapp_cloud'" in str(index.dialect_options["postgresql"]["where"])


def test_touchpoint_has_claimed_at_and_a_sending_index():
    table = Touchpoint.__table__
    assert "claimed_at" in table.c
    assert "ix_touchpoint_sending" in {index.name for index in table.indexes}
