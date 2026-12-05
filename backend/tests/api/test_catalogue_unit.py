"""Catalogue endpoints without a database: who may change what, and input validation."""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.api.deps import get_current_user

P = "/api/v1/programmes"
WRITES = [
    ("post", P, {"json": {"code": "AB", "name": "A"}}),
    ("patch", f"{P}/AB", {"json": {"name": "B"}}),
    ("post", f"{P}/AB/deactivate", {}),
    ("post", f"{P}/AB/activate", {}),
    ("put", f"{P}/AB/eligibility", {"json": {}}),
    ("delete", f"{P}/AB/eligibility", {}),
    ("post", f"{P}/import", {"files": {"file": ("p.csv", b"code,name\n", "text/csv")}}),
    ("post", "/api/v1/intakes", {"json": {"name": "X", "starts_on": "2027-01-01"}}),
    ("patch", "/api/v1/intakes/1", {"json": {"is_open": False}}),
    ("post", "/api/v1/offers", {"json": {"code": "eb", "title": "T"}}),
    ("patch", "/api/v1/offers/1", {"json": {"is_active": False}}),
]
READS = [P, f"{P}/AB", "/api/v1/intakes", "/api/v1/intakes/1", "/api/v1/offers", "/api/v1/offers/1"]


def fake_user(role: str):
    return SimpleNamespace(id=uuid.uuid4(), role=role, is_active=True)


@pytest.fixture
def client_as(build_app):
    def _make(role: str | None):
        app = build_app()
        if role:
            app.dependency_overrides[get_current_user] = lambda: fake_user(role)
        return TestClient(app, raise_server_exceptions=False)

    return _make


@pytest.mark.parametrize("url", READS)
def test_reading_needs_login(client_as, url):
    with client_as(None) as c:
        assert c.get(url).status_code == 401


@pytest.mark.parametrize(("method", "url", "kwargs"), WRITES)
@pytest.mark.parametrize("role", ["manager", "counsellor"])
def test_changes_are_admin_only(client_as, method, url, kwargs, role):
    with client_as(role) as c:
        response = getattr(c, method)(url, **kwargs) if method != "delete" else c.delete(url)
    assert response.status_code == 403, response.text
    assert response.json()["error"]["code"] == "forbidden"


@pytest.mark.parametrize(
    ("method", "url", "body"),
    [
        ("post", P, {"code": "x", "name": "A"}),
        ("post", P, {"code": "AB", "name": "A", "level": "phd"}),
        ("post", P, {"code": "AB", "name": "A", "total_fee_inr": 10, "emi_from_inr": 20}),
        ("patch", f"{P}/AB", {"name": None}),
        ("patch", f"{P}/AB", {"code": "NEW"}),
        ("put", f"{P}/AB/eligibility", {"min_graduation_pct": 120}),
        (
            "post",
            "/api/v1/intakes",
            {"name": "X", "starts_on": "2027-01-01", "application_deadline": "2027-02-01"},
        ),
        ("post", "/api/v1/offers", {"code": "e b", "title": "T"}),
        (
            "post",
            "/api/v1/offers",
            {"code": "eb", "title": "T", "valid_from": "2026-12-01", "valid_to": "2026-11-01"},
        ),
    ],
)
def test_bad_input_is_422(client_as, method, url, body):
    with client_as("admin") as c:
        response = getattr(c, method)(url, json=body)
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "validation_error"


def test_list_filter_validation(client_as):
    with client_as("counsellor") as c:
        assert c.get(P, params={"level": "phd"}).status_code == 422
        assert c.get(P, params={"mode": "boat"}).status_code == 422
        assert c.get("/api/v1/intakes", params={"open": "maybe"}).status_code == 422
        assert c.get("/api/v1/intakes/abc").status_code == 422


def test_import_needs_a_file(client_as):
    with client_as("admin") as c:
        assert c.post(f"{P}/import").status_code == 422
