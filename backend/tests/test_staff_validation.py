"""Staff field rules and request shapes (no database)."""

from __future__ import annotations

import pytest

pytest.importorskip("sqlalchemy")
pytest.importorskip("pgvector")

from pydantic import ValidationError  # noqa: E402

from app.api.schemas.staff import StaffCreateIn, StaffOut, StaffUpdateIn  # noqa: E402
from app.services.staff_service import (  # noqa: E402
    normalise_languages,
    normalise_phone,
    normalise_programme_codes,
)


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        (["en"], ["en"]),
        ([" HI ", "en", "hi"], ["hi", "en"]),
        (["mr", "ta", "kok"], ["mr", "ta", "kok"]),
    ],
)
def test_languages_are_tidied(given, expected):
    assert normalise_languages(given) == expected


@pytest.mark.parametrize("bad", [[], ["english"], ["e"], ["h1"], ["hinglish"], [""]])
def test_bad_languages_are_rejected(bad):
    with pytest.raises(ValueError):
        normalise_languages(bad)


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        ("9876543210", "+919876543210"),
        ("98765 43210", "+919876543210"),
        ("098765-43210", "+919876543210"),
        ("919876543210", "+919876543210"),
        ("+91 98765 43210", "+919876543210"),
        ("+44 20 7946 0958", "+442079460958"),
        ("(+91) 98765-43210", "+919876543210"),
        ("", None),
        (None, None),
    ],
)
def test_phones_become_e164(given, expected):
    assert normalise_phone(given) == expected


@pytest.mark.parametrize("bad", ["12345", "5876543210", "+0123456789", "98765abcde", "+91"])
def test_bad_phones_are_rejected(bad):
    with pytest.raises(ValueError):
        normalise_phone(bad)


def test_programme_codes_trimmed_and_unique():
    assert normalise_programme_codes([" NVU-OMBA", "NVU-OMBA", "X"]) == ["NVU-OMBA", "X"]
    assert normalise_programme_codes([]) == []
    with pytest.raises(ValueError):
        normalise_programme_codes(["  "])


def valid_create(**overrides):
    data = {"full_name": " Priya Sharma ", "email": "priya@example.com", "password": "x"}
    data.update(overrides)
    return StaffCreateIn(**data)


def test_create_defaults_and_cleaning():
    body = valid_create(phone_e164="98765 43210", languages=["EN", "hi"], crm_user_id="  ")
    assert body.full_name == "Priya Sharma"
    assert body.role == "counsellor"
    assert body.languages == ["en", "hi"]
    assert body.phone_e164 == "+919876543210"
    assert body.crm_user_id is None
    assert body.max_open_leads == 40 and body.is_available is True
    profile = body.profile()
    assert "password" not in profile and "email" not in profile
    assert profile["programme_codes"] == []


@pytest.mark.parametrize(
    "overrides",
    [
        {"email": "not-an-email"},
        {"full_name": "   "},
        {"role": "owner"},
        {"max_open_leads": -1},
        {"max_open_leads": 501},
        {"languages": []},
        {"phone_e164": "123"},
        {"is_active": False},  # not settable on create
        {"password_hash": "x"},  # unknown fields are refused
    ],
)
def test_create_rejects_bad_input(overrides):
    with pytest.raises(ValidationError):
        valid_create(**overrides)


def test_update_only_sends_given_fields():
    assert StaffUpdateIn(max_open_leads=30).changes() == {"max_open_leads": 30}
    assert StaffUpdateIn(role="manager").changes() == {"role": "manager"}
    assert StaffUpdateIn(phone_e164=None, crm_user_id=None).changes() == {
        "phone_e164": None,
        "crm_user_id": None,
    }
    assert StaffUpdateIn().changes() == {}


@pytest.mark.parametrize("field", ["full_name", "email", "role", "languages", "max_open_leads"])
def test_update_refuses_null_for_required_fields(field):
    with pytest.raises(ValidationError):
        StaffUpdateIn(**{field: None})


def test_update_refuses_fields_that_have_their_own_endpoint():
    for field in ("is_active", "password", "id"):
        with pytest.raises(ValidationError):
            StaffUpdateIn(**{field: "x"})


def test_staff_response_has_no_secret_fields():
    fields = set(StaffOut.model_fields)
    assert not fields & {"password", "password_hash", "token_version", "credential"}
    assert {"open_leads", "free_capacity"} <= fields
