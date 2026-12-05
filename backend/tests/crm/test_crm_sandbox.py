"""Setup, seed and cleanup against an in-memory Dataverse: only what is missing is created,
only test data is created or deleted."""

import pytest
from tests.crm.conftest import make_settings

from app.integrations.crm.dataverse import schema as S
from app.integrations.crm.dataverse import seed, setup
from app.integrations.crm.errors import CrmError

QUIET = {"progress": lambda message: None}


def test_setup_preview_changes_nothing(server, client):
    plan = setup.plan(client, "yp", "LeadQualificationSandbox")
    assert plan.problems == []
    assert [a.name for a in plan.actions if a.kind == "table"] == [
        "yp_counsellor",
        "yp_enquiry",
        "yp_crmactivity",
    ]
    assert server.writes() == []


def test_setup_creates_everything_once(server, client):
    plan = setup.plan(client, "yp", "LeadQualificationSandbox")
    created = setup.apply(client, plan, **QUIET)
    assert created == len(plan.actions) and server.published == 1
    assert set(server.tables) == {"yp_counsellor", "yp_enquiry", "yp_crmactivity"}
    columns = server.tables["yp_enquiry"]["columns"]
    assert columns["yp_leadnumber"]["AutoNumberFormat"] == "DV-{SEQNUM:6}"
    assert columns["yp_email"]["FormatName"] == {"Value": "Text"}
    assert columns["yp_enquirydate"]["DateTimeBehavior"] == {"Value": "DateOnly"}
    assert (
        "yp_assignedcounsellor" in columns
        and "yp_leadnumberkey" in server.tables["yp_enquiry"]["keys"]
    )
    options = columns["yp_aiqualificationstatus"]["OptionSet"]["Options"]
    assert options[0]["Value"] == 727000000  # publisher option prefix 72700
    assert all(
        h.get("MSCRM.SolutionUniqueName") == "LeadQualificationSandbox"
        for m, _, _, _, h in server.calls
        if m == "POST" and "Definitions" in _
    )
    again = setup.plan(client, "yp", "LeadQualificationSandbox")
    assert again.actions == [] and len(again.existing_tables) == 3


def test_setup_adds_only_a_missing_column(ready, client):
    del ready.tables["yp_enquiry"]["columns"]["yp_banttimeline"]
    plan = setup.plan(client, "yp", "LeadQualificationSandbox")
    assert [(a.kind, a.name) for a in plan.actions] == [("column", "yp_banttimeline")]


def test_setup_refuses_a_wrong_solution_or_prefix(server, client):
    missing = setup.plan(client, "yp", "NoSuchSolution")
    assert missing.problems and "not found" in missing.problems[0]
    wrong = setup.plan(client, "ab", "LeadQualificationSandbox")
    assert any("prefix" in p for p in wrong.problems)
    with pytest.raises(CrmError) as err:
        setup.apply(client, wrong, **QUIET)
    assert err.value.kind == "unsafe" and server.writes() == []


@pytest.mark.parametrize(
    "overrides",
    [
        {"dataverse_test_data_allowed": False},
        {"crm_provider": "none"},
        {"app_env": "production"},
    ],
)
def test_test_data_needs_every_safety_switch(overrides):
    with pytest.raises(CrmError) as err:
        seed.ensure_allowed(make_settings(**overrides))
    assert err.value.kind == "unsafe"


def test_seed_plan_comes_from_the_sample_files():
    plan = seed.plan_seed("yp")
    assert plan.count(S.ENQUIRY) == 54
    assert plan.count(S.ACTIVITY) == 6
    assert plan.count(S.COUNSELLOR) >= 1
    for row in plan.rows:
        assert row.payload["yp_testdata"] is True and row.payload["yp_seedref"] == row.seed_ref
    numbers = [r.payload.get("yp_leadnumber") for r in plan.rows if r.table is S.ENQUIRY]
    assert "DV-1001" in numbers and not any(str(n).startswith("CRM") for n in numbers)
    assert any("CRM9999" in w for w in plan.warnings)  # the orphan activity is noted


def test_seed_creates_once_then_skips(ready, client):
    first = seed.apply_seed(client, "yp", seed.plan_seed("yp"), **QUIET)
    assert first.created["yp_enquiry"] == 54 and first.created["yp_crmactivity"] == 6
    posts = len(ready.writes())
    second = seed.apply_seed(client, "yp", seed.plan_seed("yp"), **QUIET)
    assert second.created == {"yp_counsellor": 0, "yp_enquiry": 0, "yp_crmactivity": 0}
    assert second.skipped["yp_enquiry"] == 54 and len(ready.writes()) == posts


def test_seed_links_activities_and_counsellors(seeded):
    activities = list(seeded.rows["yp_crmactivity"].values())
    linked = [a for a in activities if a.get("_yp_enquiry_value")]
    assert len(linked) == 5  # CRM9999 has no lead in the sample file
    assert {a["yp_activitytype"] for a in activities} <= {727000000, 727000001}
    leads = seeded.rows["yp_enquiry"].values()
    assert any(row.get("_yp_assignedcounsellor_value") for row in leads)


def test_seed_does_not_overwrite_a_real_record(ready, client):
    ready.add_row("yp_enquiry", {"yp_leadnumber": "DV-1001", "yp_name": "Typed by a person"})
    result = seed.apply_seed(client, "yp", seed.plan_seed("yp"), **QUIET)
    assert any(r.startswith("DV-1001") for r in result.refused)
    real = [r for r in ready.rows["yp_enquiry"].values() if r.get("yp_name") == "Typed by a person"]
    assert len(real) == 1 and real[0].get("yp_testdata") is None


def test_cleanup_deletes_only_seeded_test_rows(seeded, client):
    real = seeded.add_row("yp_enquiry", {"yp_name": "Real person", "yp_leadnumber": "DV-9"})
    flagged_only = seeded.add_row("yp_enquiry", {"yp_name": "Flag but no ref", "yp_testdata": True})
    listed = seed.plan_cleanup(client, "yp")
    assert len(listed["yp_enquiry"]) == 54 and len(listed["yp_crmactivity"]) == 6
    before = len(seeded.writes())
    deleted = seed.apply_cleanup(client, "yp", listed, **QUIET)
    assert deleted == sum(len(v) for v in listed.values())
    assert set(seeded.rows["yp_enquiry"]) == {real, flagged_only}
    assert seeded.rows["yp_crmactivity"] == {} and seeded.rows["yp_counsellor"] == {}
    assert all(m == "DELETE" for m, _ in seeded.writes()[before:])


def test_cleanup_preview_makes_no_writes(seeded, client):
    before = len(seeded.writes())
    seed.plan_cleanup(client, "yp")
    assert len(seeded.writes()) == before


def test_cleanup_refuses_odd_ids(seeded, client):
    with pytest.raises(CrmError) as err:
        seed.apply_cleanup(client, "yp", {"yp_enquiry": [("../../x", "ref")]}, **QUIET)
    assert err.value.kind == "unsafe"


def test_a_read_only_role_cannot_seed(ready, client):
    ready.writable = False
    with pytest.raises(CrmError) as err:
        seed.apply_seed(client, "yp", seed.plan_seed("yp"), **QUIET)
    assert err.value.kind == "permission"
