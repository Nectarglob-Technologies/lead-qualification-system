"""Step 17a endpoints without a database: login, roles and input checks."""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.api.deps import get_current_user

V = "/api/v1/conversations"
CALLS = [
    ("post", V, {"json": {"lead_id": str(uuid.uuid4())}}),
    ("post", f"{V}/1/messages", {"json": {"text": "hello"}}),
    ("get", f"{V}/1", {}),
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
def test_counsellors_cannot_use_the_test_conversations_yet(client_as, method, url, kwargs):
    with client_as("counsellor") as c:
        assert getattr(c, method)(url, **kwargs).status_code == 403


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"text": "   "},
        {"text": "x" * 2001},
        {"quick_reply": "y" * 201},
        {"text": "hi", "extra": 1},
    ],
)
def test_message_input_is_checked(client_as, body):
    with client_as("manager") as c:
        assert c.post(f"{V}/1/messages", json=body).status_code == 422


@pytest.mark.parametrize(
    "body", [{}, {"lead_id": "not-a-uuid"}, {"lead_id": str(uuid.uuid4()), "channel": "fax"}]
)
def test_start_input_is_checked(client_as, body):
    with client_as("admin") as c:
        assert c.post(V, json=body).status_code == 422
