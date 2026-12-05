"""The Dataverse connector reads exactly what the file import would read; it never writes."""

from datetime import UTC, datetime

import pytest

from app.integrations.crm import CrmUpdate, WriteBackDisabledError, build_connector
from app.integrations.crm.dataverse.connector import DataverseConnector
from app.integrations.crm.fake import SAMPLE_LEADS, FakeConnector
from app.integrations.crm.validate import validate_activities, validate_leads
from app.services.lead_parsing import map_row, read_table, suggest_mapping


def csv_check():
    """What the import wizard's check computes for docs/sample_leads.csv (same steps)."""
    headers, rows, _ = read_table(SAMPLE_LEADS.read_bytes(), SAMPLE_LEADS.name, None)
    mapping = {h: f for h, f in suggest_mapping(headers).items() if f}
    items = [map_row(row, mapping) for _, row in rows]
    return {
        "total": len(items),
        "rejected": sorted(i.reject for i in items if i.reject),
        "would_import": sum(not i.reject for i in items),
    }


@pytest.fixture
def connector(client):
    return DataverseConnector(client, prefix="yp", solution="LeadQualificationSandbox")


def test_check_reports_tables_and_counts(seeded, connector):
    result = connector.check()
    assert result.ok and result.login_ok
    counts = {t.name: t.records for t in result.tables}
    assert counts["yp_enquiry"] == 54 and counts["yp_crmactivity"] == 6
    assert all(t.newest_change is not None for t in result.tables if t.records)


def test_check_before_setup_says_what_to_do(server, connector):
    result = connector.check()
    assert result.login_ok and not result.ok
    assert all(not t.found and "dataverse_setup" in t.problem for t in result.tables)


def test_check_notices_a_prefix_mismatch(seeded, client):
    seeded.solutions["LeadQualificationSandbox"]["publisherid"]["customizationprefix"] = "ab"
    result = DataverseConnector(client, prefix="yp", solution="LeadQualificationSandbox").check()
    assert any("prefix" in p for p in result.problems) and not result.ok


def test_leads_from_dataverse_match_the_file_check(seeded, connector):
    leads = list(connector.fetch_leads())
    report = validate_leads(leads)
    expected = csv_check()
    assert report.total == expected["total"] == 54
    assert report.would_import == expected["would_import"] == 53
    assert sorted(reason for _, reason in report.rejected_examples) == expected["rejected"]
    assert report.test_records == 54 and report.unknown_fields == []
    priya = next(lead for lead in leads if lead.crm_lead_id == "DV-1001")
    assert priya.fields["full_name"] == "Priya Sharma" and priya.etag
    assert priya.fields["enquiry_date"] == "2025-12-10"


def test_fake_connector_matches_the_file_check_too():
    report = validate_leads(FakeConnector().fetch_leads())
    expected = csv_check()
    assert (report.total, report.would_import) == (expected["total"], expected["would_import"])
    assert report.warning_counts  # same warnings as the wizard (typos, fake numbers ...)


def test_only_records_changed_since(seeded, connector):
    rows = sorted(seeded.rows["yp_enquiry"].values(), key=lambda r: r["modifiedon"])
    since = datetime.fromisoformat(rows[50]["modifiedon"].replace("Z", "+00:00"))
    recent = list(connector.fetch_leads(since=since))
    assert len(recent) == 4
    query = [q for m, p, q, *_ in seeded.calls if m == "GET" and p == "yp_enquiries"][-1]
    assert query["$filter"] == f"modifiedon ge {rows[50]['modifiedon']}"


def test_paging(seeded, client):
    seeded.page_size_cap = 10
    leads = list(DataverseConnector(client, prefix="yp").fetch_leads())
    assert len(leads) == 54
    assert len(list(DataverseConnector(client, prefix="yp").fetch_leads(limit=12))) == 12


def test_activities_are_linked_and_agent_notes_left_out(seeded, connector):
    first_lead = next(iter(seeded.rows["yp_enquiry"]))
    seeded.add_row(
        "yp_crmactivity",
        {
            "yp_name": "AI note",
            "yp_createdbyagent": True,
            "yp_notes": "written by the agent",
            "_yp_enquiry_value": first_lead,
        },
    )
    activities = list(connector.fetch_activities())
    assert len(activities) == 6  # the agent's own note is not read back
    leads = {lead.crm_lead_id for lead in connector.fetch_leads()}
    report = validate_activities(activities, leads)
    assert report.linked == 5 and report.not_linked == 1
    rnr = [a for a in activities if a.fields.get("last_disposition", "").upper().startswith("RNR")]
    assert rnr and all(a.fields["crm_lead_id"].startswith("DV-") for a in rnr)
    assert all(a.fields.get("phone") for a in rnr)  # from the linked lead, to match like a file


def test_reading_never_writes(seeded, connector):
    before = len(seeded.writes())
    connector.check()
    list(connector.fetch_leads())
    list(connector.fetch_activities())
    assert len(seeded.writes()) == before


@pytest.mark.parametrize(
    "make",
    [
        lambda client: DataverseConnector(client, prefix="yp"),
        lambda client: FakeConnector(),
    ],
)
def test_write_back_is_refused(client, make):
    with pytest.raises(WriteBackDisabledError):
        make(client).push(CrmUpdate("status", "DV-1001", None, {"status": "Hot"}))


def test_build_connector_picks_the_provider(settings):
    from tests.crm.conftest import make_settings

    assert isinstance(build_connector(make_settings(crm_provider="fake")), FakeConnector)
    assert isinstance(build_connector(settings), DataverseConnector)


def test_permission_problem_is_clear(seeded, connector):
    seeded.fail_next.append(("yp_enquiries", 403, {}))
    with pytest.raises(Exception) as err:
        list(connector.fetch_leads())
    assert "security role" in str(err.value)


def test_fake_connector_since_filter():
    fake = FakeConnector()
    newest = max(lead.modified_at for lead in fake.leads)
    assert [lead.modified_at for lead in fake.fetch_leads(since=newest)] == [newest]
    assert newest.tzinfo is UTC
