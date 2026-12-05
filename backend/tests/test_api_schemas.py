"""Response shapes: paging maths, error body, money values (no FastAPI or database)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.api.schemas.common import Page, PageParams, error_payload, page_count
from app.api.schemas.programmes import ProgrammeDetail, ProgrammeSummary


@pytest.mark.parametrize(
    ("total", "size", "pages"),
    [(0, 50, 0), (1, 50, 1), (50, 50, 1), (51, 50, 2), (245, 50, 5), (3, 1, 3)],
)
def test_page_count(total, size, pages):
    assert page_count(total, size) == pages


def test_page_offsets():
    assert PageParams(page=1, page_size=50).offset == 0
    assert PageParams(page=3, page_size=20).offset == 40


def test_page_create():
    page = Page[int].create([1, 2], total=5, params=PageParams(page=2, page_size=2))
    assert page.model_dump() == {"items": [1, 2], "total": 5, "page": 2, "page_size": 2, "pages": 3}


def test_error_payload_shape():
    assert error_payload("not_found", "Missing.", None, "req-1") == {
        "error": {
            "code": "not_found",
            "message": "Missing.",
            "details": None,
            "request_id": "req-1",
        }
    }


def programme_row(**overrides):
    row = dict(
        code="NVU-OMBA",
        name="Online MBA",
        university="NVU",
        level="pg",
        mode="online",
        specialisations=["Marketing"],
        duration_months=24,
        total_fee_inr=Decimal("160000.00"),
        emi_from_inr=Decimal("6700.00"),
        accreditations=["UGC-DEB"],
        is_active=True,
        description="Two-year online MBA",
        brochure_url=None,
        aliases=["online mba"],
        eligibility_rule=SimpleNamespace(
            min_qualification="graduate",
            min_graduation_pct=Decimal("50.00"),
            min_work_experience_years=Decimal("0.0"),
            min_age=None,
            notes=None,
        ),
        intakes=[
            SimpleNamespace(
                id=1, name="January 2027", starts_on=date(2027, 1, 5),
                application_deadline=date(2026, 12, 15), is_open=True,
            )
        ],
    )  # fmt: skip
    row.update(overrides)
    return SimpleNamespace(**row)


def test_programme_detail_from_model_object_with_numbers_as_json_numbers():
    detail = ProgrammeDetail.model_validate(programme_row())
    data = detail.model_dump(mode="json")
    assert data["total_fee_inr"] == 160000.0
    assert data["eligibility_rule"]["min_graduation_pct"] == 50.0
    assert data["intakes"][0]["starts_on"] == "2027-01-05"


def test_programme_summary_hides_detail_fields():
    data = ProgrammeSummary.model_validate(programme_row()).model_dump(mode="json")
    assert "aliases" not in data and "eligibility_rule" not in data
    assert data["code"] == "NVU-OMBA"


def test_missing_fee_is_null():
    data = ProgrammeSummary.model_validate(programme_row(total_fee_inr=None)).model_dump(
        mode="json"
    )
    assert data["total_fee_inr"] is None
