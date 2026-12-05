"""Programme endpoints through the full chain: HTTP -> session -> models -> PostgreSQL.

Test programmes are created inside the rolled-back test transaction: nothing stays behind.
"""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

import pytest

pytest.importorskip("fastapi")

from app.models import Intake, Programme, ProgrammeEligibilityRule  # noqa: E402

pytestmark = pytest.mark.integration


@pytest.fixture
def h(auth_headers):
    """Login headers for a counsellor (any role may read programmes)."""
    return auth_headers("counsellor")


def test_login_required(api_client):
    assert api_client.get("/api/v1/programmes").status_code == 401


@pytest.fixture
def prefix(db_session):
    """Three test programmes with a unique code prefix; returns the prefix."""
    tag = f"TSTAPI{uuid.uuid4().hex[:6].upper()}"
    for i, name in enumerate(["Alpha MBA", "Beta PGDM", "Gamma Certificate"], start=1):
        programme = Programme(
            code=f"{tag}-{i}",
            name=f"{name} {tag}",
            total_fee_inr=Decimal("150000.00") + i,
            is_active=(i != 3),
        )
        if i == 1:
            programme.eligibility_rule = ProgrammeEligibilityRule(
                min_qualification="graduate", min_graduation_pct=Decimal("50")
            )
            programme.intakes.append(
                Intake(
                    name="January 2027",
                    starts_on=date(2027, 1, 5),
                    application_deadline=date(2026, 12, 15),
                )
            )
        db_session.add(programme)
    db_session.flush()
    return tag


def test_list_is_paged(api_client, prefix, h):
    page1 = api_client.get(f"/api/v1/programmes?q={prefix}&page_size=2", headers=h).json()
    assert page1["total"] == 3 and page1["pages"] == 2 and page1["page"] == 1
    assert [p["code"] for p in page1["items"]] == [f"{prefix}-1", f"{prefix}-2"]

    page2 = api_client.get(f"/api/v1/programmes?q={prefix}&page_size=2&page=2", headers=h).json()
    assert [p["code"] for p in page2["items"]] == [f"{prefix}-3"]

    beyond = api_client.get(f"/api/v1/programmes?q={prefix}&page_size=2&page=5", headers=h).json()
    assert beyond["items"] == [] and beyond["total"] == 3


def test_active_filter(api_client, prefix, h):
    active = api_client.get(f"/api/v1/programmes?q={prefix}&active=true", headers=h).json()
    assert active["total"] == 2
    inactive = api_client.get(f"/api/v1/programmes?q={prefix}&active=false", headers=h).json()
    assert [p["code"] for p in inactive["items"]] == [f"{prefix}-3"]


def test_search_treats_wildcards_as_text(api_client, prefix, h):
    assert api_client.get("/api/v1/programmes?q=%25%25%25", headers=h).json()["total"] == 0
    assert api_client.get(f"/api/v1/programmes?q={prefix.lower()}", headers=h).json()["total"] == 3


def test_detail_includes_eligibility_and_intakes(api_client, prefix, h):
    response = api_client.get(f"/api/v1/programmes/{prefix}-1", headers=h)
    assert response.status_code == 200
    body = response.json()
    assert body["total_fee_inr"] == 150001.0
    assert body["eligibility_rule"]["min_graduation_pct"] == 50.0
    assert body["intakes"][0]["name"] == "January 2027"
    assert body["intakes"][0]["starts_on"] == "2027-01-05"


def test_unknown_programme_is_404_in_standard_format(api_client, h):
    response = api_client.get("/api/v1/programmes/NO-SUCH-CODE", headers=h)
    assert response.status_code == 404
    error = response.json()["error"]
    assert error["code"] == "not_found"
    assert "NO-SUCH-CODE" in error["message"]
    assert error["request_id"] == response.headers["X-Request-ID"]


def test_invalid_paging_is_rejected(api_client, h):
    assert api_client.get("/api/v1/programmes?page_size=101", headers=h).status_code == 422
    assert api_client.get("/api/v1/programmes?page=0", headers=h).status_code == 422
