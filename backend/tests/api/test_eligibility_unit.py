"""Step 16 endpoints without a database: login, roles and input checks."""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.api.deps import get_current_user

V = "/api/v1"
LEAD = f"{V}/leads/{uuid.uuid4()}"
CALLS = [
    ("post", f"{LEAD}/eligibility/check", {"json": {}}),
    ("get", f"{LEAD}/eligibility", {}),
    (
        "post",
        f"{LEAD}/eligibility/review",
        {"json": {"programme_code": "NVU-OMBA", "status": "eligible", "note": "checked"}},
    ),
    ("post", f"{V}/eligibility/check", {"json": {"profile": {"qualification": "graduate"}}}),
    ("post", f"{V}/eligibility/recheck", {"json": {"programme_code": "NVU-OMBA"}}),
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


def test_counsellors_cannot_recheck_all_leads(client_as):
    with client_as("counsellor") as c:
        response = c.post(f"{V}/eligibility/recheck", json={"programme_code": "NVU-OMBA"})
    assert response.status_code == 403


@pytest.mark.parametrize(
    "body",
    [
        {"profile": {"qualification": "phd"}},
        {"profile": {"graduation_pct": 120}},
        {"profile": {"work_experience_years": -1}},
        {"profile": {}, "extra": 1},
    ],
)
def test_what_if_input_is_checked(client_as, body):
    with client_as("counsellor") as c:
        assert c.post(f"{V}/eligibility/check", json=body).status_code == 422


@pytest.mark.parametrize(
    "body",
    [
        {"programme_code": "NVU-OMBA", "status": "maybe", "note": "checked"},
        {"programme_code": "NVU-OMBA", "status": "eligible", "note": "x"},
        {"programme_code": "NVU-OMBA", "status": "needs_review", "note": "checked"},
    ],
)
def test_review_input_is_checked(client_as, body):
    with client_as("counsellor") as c:
        assert c.post(f"{LEAD}/eligibility/review", json=body).status_code == 422


def test_what_if_answer(client_as, monkeypatch):
    from app.services import eligibility as E
    from app.services import eligibility_service as service

    seen = {}

    def fake_what_if(session, profile, programme_code=None):
        seen.update(profile=profile, programme=programme_code)
        info = E.ProgrammeInfo("NVU-OMBA", "Online MBA", "NVU", "pg")
        decision = E.evaluate(profile, E.Rule("NVU-OMBA", "graduate", 50))
        return [service.ProgrammeDecision(info, decision)], []

    monkeypatch.setattr(service, "what_if", fake_what_if)
    with client_as("counsellor") as c:
        response = c.post(
            f"{V}/eligibility/check",
            json={
                "profile": {"qualification": "graduate", "graduation_pct": 45},
                "programme_code": "NVU-OMBA",
            },
        )
    assert response.status_code == 200, response.text
    decision = response.json()["decisions"][0]
    assert decision["status"] == "not_eligible"
    assert decision["summary"] == "Graduation 45% is below the 50% minimum"
    assert seen["profile"].graduation_pct == 45 and seen["programme"] == "NVU-OMBA"
