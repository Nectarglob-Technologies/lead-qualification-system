"""Catalogue field rules and request shapes (no database)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

pytest.importorskip("sqlalchemy")
pytest.importorskip("pgvector")

from pydantic import ValidationError  # noqa: E402

from app.api.schemas.catalogue import (  # noqa: E402
    EligibilityIn,
    IntakeCreateIn,
    IntakeUpdateIn,
    OfferCreateIn,
    OfferUpdateIn,
    ProgrammeCreateIn,
    ProgrammeUpdateIn,
)
from app.services import catalogue_service as cat  # noqa: E402


@pytest.mark.parametrize(
    ("given", "expected"),
    [(" nvu-omba ", "NVU-OMBA"), ("NVU-PGC-HRM", "NVU-PGC-HRM"), ("ab", "AB"), ("A1", "A1")],
)
def test_programme_codes(given, expected):
    assert cat.normalise_code(given) == expected


@pytest.mark.parametrize("bad", ["N", "NVU OMBA", "-X", "X_Y", "x" * 51, ""])
def test_bad_programme_codes(bad):
    with pytest.raises(ValueError):
        cat.normalise_code(bad)


def test_aliases_lists_and_offer_codes():
    assert cat.normalise_aliases([" MBA  Online ", "mba online", "Distance MBA"]) == [
        "mba online",
        "distance mba",
    ]
    assert cat.tidy_list([" HR ", "HR", "Marketing"], "specialisations") == ["HR", "Marketing"]
    assert cat.normalise_offer_code(" Early_Bird_Jan27 ") == "early_bird_jan27"
    for bad in ([""], ["x" * 101]):
        with pytest.raises(ValueError):
            cat.normalise_aliases(bad)
    with pytest.raises(ValueError):
        cat.normalise_offer_code("early bird")


def test_fee_and_date_rules():
    cat.check_fees(Decimal(100), Decimal(100))
    cat.check_fees(None, Decimal(5))
    with pytest.raises(ValueError):
        cat.check_fees(Decimal(100), Decimal(101))
    cat.check_dates(date(2026, 1, 1), date(2026, 1, 1), "x")
    with pytest.raises(ValueError):
        cat.check_dates(date(2026, 1, 2), date(2026, 1, 1), "x")


def test_today_in_india_uses_india_time():
    from datetime import UTC, datetime

    assert cat.today_in_india(datetime(2026, 11, 20, 18, 30, tzinfo=UTC)) == date(2026, 11, 21)


def test_programme_create_is_tidied():
    body = ProgrammeCreateIn(
        code=" nvu-omba ",
        name="  Online   MBA ",
        level="pg",
        aliases=[" MBA  Online ", "mba online"],
        specialisations=[" HR ", "HR"],
        total_fee_inr="160000",
        emi_from_inr=6700,
    )
    assert (body.code, body.name, body.aliases, body.specialisations) == (
        "NVU-OMBA",
        "Online MBA",
        ["mba online"],
        ["HR"],
    )
    values = body.values()
    assert values["level"] == "pg" and "code" not in values and "is_active" not in values


@pytest.mark.parametrize(
    "bad",
    [
        {"code": "x", "name": "A"},
        {"code": "AB", "name": " "},
        {"code": "AB", "name": "A", "level": "phd"},
        {"code": "AB", "name": "A", "mode": "boat"},
        {"code": "AB", "name": "A", "total_fee_inr": 100, "emi_from_inr": 200},
        {"code": "AB", "name": "A", "total_fee_inr": -1},
        {"code": "AB", "name": "A", "duration_months": 0},
        {"code": "AB", "name": "A", "brochure_url": "ftp://x"},
        {"code": "AB", "name": "A", "aliases": [""]},
        {"code": "AB", "name": "A", "created_by": "x"},
    ],
)
def test_programme_create_rejects(bad):
    with pytest.raises(ValidationError):
        ProgrammeCreateIn(**bad)


def test_programme_update_sends_only_given_fields():
    assert ProgrammeUpdateIn(total_fee_inr=None, mode="online").changes() == {
        "mode": "online",
        "total_fee_inr": None,
    }
    for bad in ({"name": None}, {"aliases": None}, {"code": "NEW"}, {"is_active": False}):
        with pytest.raises(ValidationError):
            ProgrammeUpdateIn(**bad)


def test_eligibility_rule_shape():
    values = EligibilityIn(
        min_qualification="graduate", min_graduation_pct=50, notes=" ok "
    ).values()
    assert values["min_qualification"] == "graduate" and values["notes"] == "ok"
    assert values["other_rules"] == {}
    for bad in ({"min_graduation_pct": 101}, {"min_qualification": "masters"}, {"min_age": 5}):
        with pytest.raises(ValidationError):
            EligibilityIn(**bad)


def test_intake_shapes():
    intake = IntakeCreateIn(
        programme_code=" nvu-omba ",
        name=" January  2027 ",
        starts_on="2027-01-05",
        application_deadline="2026-12-15",
    )
    assert intake.programme_code == "NVU-OMBA" and intake.name == "January 2027"
    assert (
        IntakeCreateIn(programme_code="", name="All", starts_on="2027-01-01").programme_code is None
    )
    with pytest.raises(ValidationError):
        IntakeCreateIn(name="X", starts_on="2027-01-05", application_deadline="2027-02-01")
    assert IntakeUpdateIn(is_open=False).changes() == {"is_open": False}
    with pytest.raises(ValidationError):
        IntakeUpdateIn(starts_on=None)


def test_offer_shapes():
    offer = OfferCreateIn(
        code=" Early_Bird ", title="Early bird", valid_from="2026-11-01", valid_to="2026-12-31"
    )
    assert offer.code == "early_bird" and "code" not in offer.values()
    with pytest.raises(ValidationError):
        OfferCreateIn(code="eb", title="T", valid_from="2026-12-01", valid_to="2026-11-01")
    assert OfferUpdateIn(valid_to=None, is_active=False).changes() == {
        "valid_to": None,
        "is_active": False,
    }
    with pytest.raises(ValidationError):
        OfferUpdateIn(title=None)
