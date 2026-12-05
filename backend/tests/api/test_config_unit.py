"""Steps 8-10 endpoints without a database: who may read and change the configuration."""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.api.deps import get_current_user

V = "/api/v1"
READS = [
    f"{V}/qualification/data-points",
    f"{V}/qualification/data-points/1",
    f"{V}/qualification/programmes/AB",
    f"{V}/qualification/check",
    f"{V}/scoring/configs",
    f"{V}/scoring/configs/active",
    f"{V}/scoring/configs/1",
    f"{V}/templates",
    f"{V}/templates/1",
    f"{V}/cadences",
    f"{V}/cadences/1",
    f"{V}/campaigns",
    f"{V}/campaigns/1",
]
WRITES = [
    (
        "post",
        f"{V}/qualification/data-points",
        {"code": "ab", "label": "A", "dimension": "need", "value_type": "choice"},
    ),
    ("patch", f"{V}/qualification/data-points/1", {"label": "B"}),
    ("post", f"{V}/qualification/data-points/1/options", {"code": "a", "label": "A"}),
    ("patch", f"{V}/qualification/options/1", {"points": 1}),
    ("post", f"{V}/qualification/data-points/1/questions", {"question_text": "Q?"}),
    ("patch", f"{V}/qualification/questions/1", {"question_text": "Q?"}),
    ("put", f"{V}/qualification/programmes/AB/data-points/1", {}),
    ("delete", f"{V}/qualification/programmes/AB/data-points/1", None),
    ("post", f"{V}/scoring/configs", {"copy_from": 1}),
    ("patch", f"{V}/scoring/configs/1", {"notes": "x"}),
    ("delete", f"{V}/scoring/configs/1", None),
    ("post", f"{V}/scoring/configs/1/validate", None),
    ("post", f"{V}/scoring/configs/1/activate", None),
    ("post", f"{V}/scoring/rollback", None),
    (
        "post",
        f"{V}/scoring/configs/1/engagement-rules",
        {
            "code": "ab",
            "description": "d",
            "condition": {"metric": "aa", "op": "eq", "value": 1},
            "points": 1,
        },
    ),
    ("delete", f"{V}/scoring/configs/1/override-rules/1", None),
    ("post", f"{V}/templates", {"code": "ab", "channel": "sms", "body": "x"}),
    ("patch", f"{V}/templates/1", {"body": "x"}),
    ("post", f"{V}/templates/1/submit", None),
    ("post", f"{V}/templates/1/approve", None),
    ("post", f"{V}/templates/1/reject", None),
    ("post", f"{V}/cadences", {"name": "C"}),
    ("patch", f"{V}/cadences/1", {"name": "C"}),
    (
        "put",
        f"{V}/cadences/1/steps",
        {"steps": [{"day_offset": 0, "channel": "sms", "template_code": "ab"}]},
    ),
    ("post", f"{V}/cadences/1/make-default", None),
    ("post", f"{V}/campaigns", {"name": "C"}),
    ("patch", f"{V}/campaigns/1", {"name": "C"}),
    ("delete", f"{V}/campaigns/1", None),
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
    return send(url) if body is None or method == "delete" else send(url, json=body)


@pytest.mark.parametrize("url", READS)
def test_reading_needs_login(client_as, url):
    with client_as(None) as c:
        assert c.get(url).status_code == 401


@pytest.mark.parametrize("url", READS)
def test_counsellors_cannot_read_the_configuration(client_as, url):
    with client_as("counsellor") as c:
        assert c.get(url).status_code == 403


@pytest.mark.parametrize(("method", "url", "body"), WRITES)
@pytest.mark.parametrize("role", ["manager", "counsellor"])
def test_changes_are_admin_only(client_as, method, url, body, role):
    with client_as(role) as c:
        response = call(c, method, url, body)
    assert response.status_code == 403, response.text


@pytest.mark.parametrize(
    ("method", "url", "body"),
    [
        (
            "post",
            f"{V}/qualification/data-points",
            {"code": "ab", "label": "A", "dimension": "money", "value_type": "choice"},
        ),
        (
            "post",
            f"{V}/qualification/data-points/1/questions",
            {"language": "hindi", "question_text": "Q"},
        ),
        ("post", f"{V}/scoring/configs", {"weight_budget": 2}),
        ("patch", f"{V}/scoring/configs/1", {"hot_min": None}),
        ("post", f"{V}/templates", {"code": "ab", "channel": "fax", "body": "x"}),
        ("put", f"{V}/cadences/1/steps", {"steps": []}),
        ("post", f"{V}/campaigns", {"name": "C", "control_group_pct": 75}),
    ],
)
def test_bad_input_is_422(client_as, method, url, body):
    with client_as("admin") as c:
        response = call(c, method, url, body)
    assert response.status_code == 422, response.text
