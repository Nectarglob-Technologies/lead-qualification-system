"""Live, READ-ONLY checks against your Dataverse sandbox (scripts\\test.ps1 -Live).

Skipped unless CRM_PROVIDER=dataverse is configured in .env. Nothing is created, changed or
deleted: seeding and cleanup stay manual (scripts\\dataverse_seed.ps1).
"""

import pytest

pytestmark = pytest.mark.live


@pytest.fixture(scope="module")
def connector():
    from app.core.config import get_settings
    from app.integrations.crm import build_connector

    settings = get_settings()
    if settings.crm_provider != "dataverse" or settings.crm_config_problems():
        pytest.skip("CRM_PROVIDER=dataverse is not configured in .env")
    return build_connector(settings)


def test_login_and_tables(connector):
    result = connector.check()
    assert result.login_ok, result.problems
    assert result.ok, [t.problem for t in result.tables if t.problem] + result.problems


def test_schema_is_complete(connector):
    from app.core.config import get_settings
    from app.integrations.crm.dataverse import setup

    settings = get_settings()
    try:
        plan = setup.plan(connector.client, settings.dataverse_prefix, settings.dataverse_solution)
    except Exception as error:  # the restricted role may not read solutions
        pytest.skip(f"cannot read the solution with this role: {error}")
    assert plan.actions == [], [a.describe() for a in plan.actions]


def test_seeded_sample_matches_the_file_check(connector):
    from app.integrations.crm.validate import validate_leads

    leads = [lead for lead in connector.fetch_leads() if lead.is_test_data]
    if not leads:
        pytest.skip("no test data: run scripts\\dataverse_seed.ps1 --apply first")
    report = validate_leads(leads)
    assert (report.total, report.would_import, report.rejected) == (54, 53, 1)


def test_since_filter_returns_only_newer_records(connector):
    leads = list(connector.fetch_leads())
    if len(leads) < 2:
        pytest.skip("needs at least 2 records")
    newest = max(lead.modified_at for lead in leads)
    recent = list(connector.fetch_leads(since=newest))
    assert recent and all(lead.modified_at >= newest for lead in recent)


def test_write_back_is_refused(connector):
    from app.integrations.crm import CrmUpdate, WriteBackDisabledError

    with pytest.raises(WriteBackDisabledError):
        connector.push(CrmUpdate("status", None, None, {}))
