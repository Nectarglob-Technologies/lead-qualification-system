"""Steps 11-14 end to end on docs/sample_leads.csv, against your real database (rolled back).

The sample file holds the walkthrough leads. CRM ids, phone numbers and emails are rewritten
with a unique tag first, so the test never collides with leads already in your database
(for example if you imported the sample with --apply). "Today" is fixed at 21 Nov 2026.
"""

from __future__ import annotations

import csv
import hashlib
import io
import uuid
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("pwdlib")

from sqlalchemy import func, select  # noqa: E402

from app.models import (  # noqa: E402
    ConsentRecord,
    DataPoint,
    ImportBatch,
    Lead,
    LeadSourceRecord,
    QualificationAnswer,
    SuppressionEntry,
)
from app.services import lead_import  # noqa: E402
from app.services.lead_parsing import parse_lead_phone  # noqa: E402

pytestmark = pytest.mark.integration
TODAY = date(2026, 11, 21)
DOCS = Path(__file__).resolve().parents[3] / "docs"


def _new_phone(tag: str, e164: str) -> str:
    digits = "".join(
        str(int(c, 16) % 10) for c in hashlib.sha256((tag + e164).encode()).hexdigest()
    )
    for start in range(0, 50):
        candidate = "9" + digits[start : start + 9]
        if "12345678" not in candidate and len(set(candidate)) > 2:
            return candidate
    return "9" + digits[:9]


def tagged(file_name: str, tag: str) -> bytes:
    """The sample file with CRM ids, valid phones and emails made unique for this test."""
    rows = list(csv.reader(io.StringIO((DOCS / file_name).read_text(encoding="utf-8"))))
    header = rows[0]
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(header)
    for row in rows[1:]:
        cells = dict(zip(header, row, strict=False))
        if cells.get("Lead ID"):
            cells["Lead ID"] = cells["Lead ID"].replace("CRM", f"{tag}-")
        phone = parse_lead_phone(cells.get("Mobile No."))
        if phone.valid:
            cells["Mobile No."] = _new_phone(tag, phone.e164)
        if cells.get("Email ID"):
            cells["Email ID"] = f"{tag.lower()}.{cells['Email ID']}"
        writer.writerow([cells.get(h, "") for h in header])
    return out.getvalue().encode()


@pytest.fixture
def tag():
    return f"T{uuid.uuid4().hex[:6].upper()}"


@pytest.fixture
def imported(db_session, tag, make_staff):
    admin = make_staff("admin")
    report = lead_import.import_leads(
        db_session,
        tagged("sample_leads.csv", tag),
        "sample_leads.csv",
        dry_run=False,
        actor=admin,
        today=TODAY,
    )
    return report, admin


def lead(db_session, tag: str, number: int) -> Lead:
    return db_session.scalars(select(Lead).where(Lead.crm_lead_id == f"{tag}-{number}")).one()


def test_dry_run_suggests_mapping_and_saves_no_leads(db_session, tag):
    report = lead_import.import_leads(
        db_session, tagged("sample_leads.csv", tag), "sample_leads.csv", dry_run=True, today=TODAY
    )
    assert report.mapping["Mobile No."] == "phone" and report.mapping["Remarks"] == "notes"
    assert report.mapping_problems == [] and report.total_rows == 54
    assert report.rejected == 1 and report.preview
    assert (
        db_session.scalar(
            select(func.count()).select_from(Lead).where(Lead.crm_lead_id.like(f"{tag}-%"))
        )
        == 0
    )
    assert db_session.get(ImportBatch, report.batch_id).status == "previewed"


def test_import_report_and_original_rows(db_session, tag, imported):
    report, _ = imported
    assert report.total_rows == 54 and report.rejected == 1 and report.imported == 53
    rejected = [r for r in report.rows if r.outcome == "rejected"]
    assert rejected[0].reason == "no phone and no email"
    batch = db_session.get(ImportBatch, report.batch_id)
    assert batch.status == "imported" and batch.imported_rows == 53
    assert report.processing["scoring"]["attempted"] == report.processing["counts"]["kept"]
    assert set(report.processing["routing"]) == {
        "assigned",
        "waiting",
        "reassigned",
        "overdue_kept",
    }
    rahul = lead(db_session, tag, 1004)
    assert rahul.raw_import["Student Name"] == "Rahul Sharma"  # original row kept untouched
    assert any(r.import_batch_id == batch.id for r in rahul.source_records)


def test_walkthrough_priorities(db_session, tag, imported):
    priya, rahul, mohit = (lead(db_session, tag, n) for n in (1001, 1004, 1005))
    assert (priya.status, priya.outreach_priority) == ("ready", 100)
    assert (rahul.status, rahul.outreach_priority) == ("ready", 50)
    assert (mohit.status, mohit.outreach_priority) == ("ready", 30)
    breakdown = priya.outreach_priority_breakdown
    assert breakdown["recency"]["points"] == 40 and breakdown["notes"]["points"] == 10
    assert breakdown["first_channel"] == "whatsapp"
    ranked = db_session.scalars(
        select(Lead.crm_lead_id)
        .where(Lead.crm_lead_id.like(f"{tag}-%"), Lead.status == "ready")
        .order_by(Lead.outreach_priority.desc(), Lead.crm_lead_id)
        .limit(1)
    ).first()
    assert ranked == f"{tag}-1001"


def test_priya_three_enquiries_become_one_lead(db_session, tag, imported):
    priya = lead(db_session, tag, 1001)
    for number in (1002, 1003):
        duplicate = lead(db_session, tag, number)
        assert duplicate.merged_into_lead_id == priya.id
        assert (duplicate.status, duplicate.exclusion_reason) == ("excluded", "duplicate")
    sources = db_session.scalars(
        select(LeadSourceRecord.lead_source).where(LeadSourceRecord.lead_id == priya.id)
    ).all()
    assert sorted(sources) == ["Google Ads", "Shiksha", "Website brochure"]
    assert priya.enquiry_date == date(2026, 9, 20) and priya.lead_source == "Website brochure"


def test_exclusions_with_reasons(db_session, tag, imported):
    expected = {
        1006: "joined_elsewhere",  # Ankita
        1007: "opted_out",  # Ankit (DND = Yes)
        1008: "enrolled",  # Meena
        1009: "active_with_counsellor",  # Rohan, callback tomorrow
        1010: "no_valid_contact",  # +91 12345 67890 and no email
    }
    for number, reason in expected.items():
        item = lead(db_session, tag, number)
        assert (item.status, item.exclusion_reason) == ("excluded", reason), number
        assert item.outreach_priority is None
    ankit = lead(db_session, tag, 1007)
    assert ankit.do_not_contact
    assert (
        db_session.scalar(
            select(SuppressionEntry).where(SuppressionEntry.phone_e164 == ankit.phone_e164)
        )
        is not None
    )


def test_email_typo_is_flagged_but_lead_kept(db_session, tag, imported):
    rahul = lead(db_session, tag, 1004)
    check = rahul.contact_check
    assert check.phone_valid and not check.email_valid
    assert "gmial" in check.details["email_issue"]
    assert check.details["email_suggestion"].endswith("@gmail.com")


def test_same_email_merged_similar_name_only_flagged(db_session, tag, imported):
    sneha, sneha2 = lead(db_session, tag, 1200), lead(db_session, tag, 1201)
    assert sneha2.merged_into_lead_id == sneha.id  # same email, different case and phone
    amit, amit2 = lead(db_session, tag, 1202), lead(db_session, tag, 1203)
    assert amit.merged_into_lead_id is None and amit2.merged_into_lead_id is None
    assert str(amit2.id) in amit.contact_check.details["possible_duplicates"]


def test_mohit_answers_prefilled_from_the_note(db_session, tag, imported):
    mohit = lead(db_session, tag, 1005)
    answers = {
        code: answer
        for answer, code in db_session.execute(
            select(QualificationAnswer, DataPoint.code)
            .join(DataPoint, DataPoint.id == QualificationAnswer.data_point_id)
            .where(QualificationAnswer.lead_id == mohit.id)
        )
    }
    if "decision_maker" in answers:  # present when your Step 8 data points include it
        assert answers["decision_maker"].source == "crm_note"
        assert answers["decision_maker"].confidence <= Decimal("0.7")  # the agent confirms it
    if "fee_fit" in answers:
        assert answers["fee_fit"].value_number == 100000
    assert mohit.outreach_priority_breakdown["opening"] == "open with EMI or scholarship"


def test_consent_recorded_with_evidence(db_session, tag, imported):
    priya = lead(db_session, tag, 1001)
    channels = db_session.scalars(
        select(ConsentRecord.channel).where(ConsentRecord.lead_id == priya.id)
    ).all()
    assert "all" in channels and "whatsapp" in channels


def test_reimport_updates_instead_of_duplicating(db_session, tag, imported):
    report, admin = imported
    again = lead_import.import_leads(
        db_session,
        tagged("sample_leads.csv", tag),
        "sample_leads.csv",
        dry_run=False,
        actor=admin,
        today=TODAY,
    )
    assert again.already_imported_batch == report.batch_id
    assert again.created == 0 and again.updated == 53
    assert lead(db_session, tag, 1001).outreach_priority == 100


def test_crm_history_file(db_session, tag, imported):
    _, admin = imported
    report = lead_import.import_crm_history(
        db_session,
        tagged("sample_crm_history.csv", tag),
        "sample_crm_history.csv",
        dry_run=False,
        actor=admin,
        today=TODAY,
    )
    reasons = sorted(r.reason for r in report.rows if r.outcome == "rejected")
    assert reasons == [
        "no disposition, note or status in this row",
        "no matching lead (crm_lead_id, phone or email)",
    ]
    unreachable = lead(db_session, tag, 1100)
    breakdown = unreachable.outreach_priority_breakdown
    if unreachable.status == "ready":
        assert breakdown["skip_calls"] is True  # RNR three times -> no more calls
    else:
        assert breakdown["history"]["skip_calls"] is True


def test_reprocessing_is_safe(db_session, tag, imported):
    from app.services import lead_pipeline

    ids = list(db_session.scalars(select(Lead.id).where(Lead.crm_lead_id.like(f"{tag}-%"))))
    mohit_id = lead(db_session, tag, 1005).id
    count = (
        select(func.count())
        .select_from(QualificationAnswer)
        .where(QualificationAnswer.lead_id == mohit_id)
    )
    before = db_session.scalar(count)
    result = lead_pipeline.process_leads(db_session, ids, today=TODAY)
    assert lead(db_session, tag, 1001).outreach_priority == 100
    assert result.counts()["merged"] == 0  # already merged the first time
    assert db_session.scalar(count) == before  # prefilled answers are not added twice


def test_import_through_the_api(api_client, auth_headers, tag):
    response = api_client.post(
        "/api/v1/imports/leads",
        files={"file": ("sample_leads.csv", tagged("sample_leads.csv", tag), "text/csv")},
        headers=auth_headers("manager"),
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["dry_run"] is True and body["mapping"]["Mobile No."] == "phone"
