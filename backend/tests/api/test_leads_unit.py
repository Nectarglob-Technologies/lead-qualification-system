"""Steps 11-14 endpoints without a database: who may import, see and change leads."""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.api.deps import get_current_user

V = "/api/v1"
LEAD = f"{V}/leads/{uuid.uuid4()}"
FILE = {"file": ("leads.csv", b"Name,Mobile\nPriya,9876543210\n", "text/csv")}
CALLS = [
    ("get", f"{V}/imports/fields", {}),
    ("get", f"{V}/imports", {}),
    ("get", f"{V}/imports/1", {}),
    ("post", f"{V}/imports/leads", {"files": FILE}),
    ("post", f"{V}/imports/crm-history", {"files": FILE}),
    ("get", f"{V}/leads", {}),
    ("get", f"{V}/leads/possible-duplicates", {}),
    ("get", LEAD, {}),
    ("post", f"{V}/leads/process", {"json": {}}),
    ("post", f"{LEAD}/merge", {"json": {"into_lead_id": str(uuid.uuid4())}}),
    ("post", f"{LEAD}/not-duplicate", {"json": {"other_lead_id": str(uuid.uuid4())}}),
    ("post", f"{LEAD}/consent", {"json": {"channel": "whatsapp", "status": "granted"}}),
    ("get", f"{V}/suppression", {}),
    ("post", f"{V}/suppression", {"json": {"phone": "9876543210"}}),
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


@pytest.mark.parametrize(("method", "url", "kwargs"), CALLS)
def test_login_required(client_as, method, url, kwargs):
    with client_as(None) as c:
        assert getattr(c, method)(url, **kwargs).status_code == 401


@pytest.mark.parametrize(("method", "url", "kwargs"), CALLS)
def test_counsellors_cannot_use_lead_management(client_as, method, url, kwargs):
    with client_as("counsellor") as c:
        assert getattr(c, method)(url, **kwargs).status_code == 403


def test_only_admins_remove_suppression_entries(client_as):
    with client_as("manager") as c:
        assert c.delete(f"{V}/suppression/1").status_code == 403


@pytest.mark.parametrize(
    ("method", "url", "kwargs"),
    [
        ("post", f"{V}/imports/leads", {}),  # no file
        ("post", f"{V}/suppression", {"json": {"reason": "opted_out"}}),  # no phone or email
        ("post", f"{V}/suppression", {"json": {"phone": "1", "reason": "spam"}}),
        ("post", f"{LEAD}/consent", {"json": {"channel": "fax", "status": "granted"}}),
        ("get", f"{V}/leads", {"params": {"min_priority": 101}}),
        ("get", f"{V}/leads/not-a-uuid", {}),
    ],
)
def test_bad_input_is_422(client_as, method, url, kwargs):
    with client_as("manager") as c:
        assert getattr(c, method)(url, **kwargs).status_code == 422
