"""Step 18 test-console endpoints without a database: login, roles and input checks."""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.api.deps import get_current_user

V = "/api/v1/console/test-leads"
ID = str(uuid.uuid4())
CALLS = [
    ("get", V, {}),
    ("post", V, {"json": {"full_name": "Rahul"}}),
    ("get", f"{V}/{ID}", {}),
    ("post", f"{V}/{ID}/messages", {"json": {"text": "hello"}}),
    ("post", f"{V}/{ID}/reset", {}),
]


def fake_user(role: str):
    return SimpleNamespace(id=uuid.uuid4(), role=role, is_active=True, full_name="Test")


@pytest.fixture
def client_as(build_app):
    def _make(role: str | None):
        app = build_app()
        if role:
            app.dependency_overrides[get_current_user] = lambda: fake_user(role)
        return TestClient(app, raise_server_exceptions=False)

    return _make


@pytest.mark.parametrize(("method", "url", "kwargs"), CALLS)
def test_login_required(client_as, method, url, kwargs):
    with client_as(None) as c:
        assert getattr(c, method)(url, **kwargs).status_code == 401


@pytest.mark.parametrize(("method", "url", "kwargs"), CALLS)
def test_counsellors_cannot_use_the_console(client_as, method, url, kwargs):
    with client_as("counsellor") as c:
        assert getattr(c, method)(url, **kwargs).status_code == 403


@pytest.mark.parametrize(
    "body",
    [
        {},  # neither a template nor a name
        {"full_name": "   "},
        {"full_name": "Rahul", "preferred_language": "fr"},
        {"template_lead_id": "not-a-uuid"},
        {"full_name": "Rahul", "phone": "+919820145678"},  # no phone on test leads
        {"full_name": "x" * 121},
    ],
)
def test_create_input_is_checked(client_as, body):
    with client_as("manager") as c:
        assert c.post(V, json=body).status_code == 422


@pytest.mark.parametrize("body", [{}, {"text": " "}, {"text": "hi", "channel": "whatsapp"}])
def test_message_input_is_checked(client_as, body):
    with client_as("admin") as c:
        assert c.post(f"{V}/{ID}/messages", json=body).status_code == 422


def test_bad_lead_id(client_as):
    with client_as("admin") as c:
        assert c.get(f"{V}/123").status_code == 422
