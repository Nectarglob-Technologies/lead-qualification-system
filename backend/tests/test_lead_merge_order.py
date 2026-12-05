"""Which lead of a duplicate group is kept, and re-import safety helpers (no database)."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from types import SimpleNamespace

import pytest

pytest.importorskip("sqlalchemy")

from app.services import lead_cleaning, lead_import  # noqa: E402

SAME_IMPORT = datetime(2026, 11, 21, 10, 0, tzinfo=UTC)


def make(crm: str, enquiry: date | None, created=SAME_IMPORT):
    return SimpleNamespace(
        id=uuid.uuid4(), crm_lead_id=crm, enquiry_date=enquiry, created_at=created
    )


def test_same_import_keeps_the_earliest_enquiry_not_a_random_one():
    for _ in range(20):  # uuids are random: the result must not depend on them
        group = [
            make("CRM1003", date(2026, 9, 20)),
            make("CRM1001", date(2025, 12, 10)),
            make("CRM1002", date(2026, 5, 2)),
        ]
        assert sorted(group, key=lead_cleaning._keep_order)[0].crm_lead_id == "CRM1001"


def test_a_lead_saved_earlier_is_kept_whatever_its_enquiry_date():
    old = make("CRM2", date(2026, 10, 1), created=datetime(2026, 1, 1, tzinfo=UTC))
    new = make("CRM1", date(2025, 1, 1))
    assert sorted([new, old], key=lead_cleaning._keep_order)[0] is old


def test_missing_enquiry_date_and_crm_id_go_last():
    a, b = make(None, None), make("CRM9", date(2026, 1, 1))
    assert sorted([a, b], key=lead_cleaning._keep_order)[0] is b


def test_same_enquiry_is_not_stored_twice():
    record = SimpleNamespace(
        crm_lead_id="CRM1",
        lead_source="Shiksha",
        enquiry_date=date(2026, 5, 2),
        course_enquired="Online MBA",
    )
    lead = SimpleNamespace(source_records=[record])
    values = {
        "lead_source": "Shiksha",
        "enquiry_date": date(2026, 5, 2),
        "course_enquired": "Online MBA",
    }
    assert lead_import._has_source_record(lead, "CRM1", values)
    assert not lead_import._has_source_record(lead, "CRM2", values)
    assert not lead_import._has_source_record(lead, "CRM1", {**values, "lead_source": "Website"})
