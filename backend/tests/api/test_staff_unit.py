"""Staff endpoints without a database: who may call what, and input validation."""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.api.deps import get_current_user

SOMEONE = f"/api/v1/staff/{uuid.uuid4()}"
ADMIN_ONLY = [
    ("post", "/api/v1/staff", {"full_name": "A", "email": "a@example.com", "password": "x"}),
    ("patch", SOMEONE, {"max_open_leads": 10}),
    ("post", f"{SOMEONE}/deactivate", None),
    ("post", f"{SOMEONE}/activate", None),
    ("post", f"{SOMEONE}/reset-password", {"new_password": "x"}),
]
ADMIN_OR_MANAGER = [
    ("get", "/api/v1/staff", None),
    ("get", SOMEONE, None),
    ("put", f"{SOMEONE}/availability", {"is_available": False}),
]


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


def call(client, method, url, body):
    send = getattr(client, method)
    return send(url, json=body) if body is not None else send(url)


@pytest.mark.parametrize(("method", "url", "body"), ADMIN_ONLY + ADMIN_OR_MANAGER)
def test_login_required(client_as, method, url, body):
    with client_as(None) as c:
        assert call(c, method, url, body).status_code == 401


def test_my_availability_needs_login(client_as):
    with client_as(None) as c:
        assert (
            c.put("/api/v1/staff/me/availability", json={"is_available": True}).status_code == 401
        )


@pytest.mark.parametrize(("method", "url", "body"), ADMIN_ONLY)
@pytest.mark.parametrize("role", ["manager", "counsellor"])
def test_admin_only_endpoints(client_as, method, url, body, role):
    with client_as(role) as c:
        response = call(c, method, url, body)
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "forbidden"


@pytest.mark.parametrize(("method", "url", "body"), ADMIN_OR_MANAGER)
def test_counsellors_cannot_manage_others(client_as, method, url, body):
    with client_as("counsellor") as c:
        assert call(c, method, url, body).status_code == 403


@pytest.mark.parametrize(
    "body",
    [
        {"email": "a@example.com", "password": "x"},  # no name
        {"full_name": "A", "email": "nope", "password": "x"},
        {"full_name": "A", "email": "a@example.com", "password": "x", "role": "owner"},
        {"full_name": "A", "email": "a@example.com", "password": "x", "languages": ["english"]},
        {"full_name": "A", "email": "a@example.com", "password": "x", "max_open_leads": 9999},
        {"full_name": "A", "email": "a@example.com", "password": "x", "is_active": False},
    ],
)
def test_create_validation_errors_use_the_standard_format(client_as, body):
    with client_as("admin") as c:
        response = c.post("/api/v1/staff", json=body)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


def test_update_validation(client_as):
    with client_as("admin") as c:
        assert c.patch(SOMEONE, json={"role": None}).status_code == 422
        assert c.patch(SOMEONE, json={"phone_e164": "12"}).status_code == 422
        assert c.patch("/api/v1/staff/not-a-uuid", json={}).status_code == 422


def test_list_filter_validation(client_as):
    with client_as("admin") as c:
        assert c.get("/api/v1/staff", params={"role": "owner"}).status_code == 422
        assert c.get("/api/v1/staff", params={"language": "english"}).status_code == 422
        assert c.get("/api/v1/staff", params={"page_size": 1000}).status_code == 422
