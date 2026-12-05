"""Step 15 endpoints without a database: who may manage documents and who may search."""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.api.deps import get_current_user

V = "/api/v1/knowledge"
FILE = {"file": ("fees.md", b"# Fees\n\nThe fee is 1,60,000.\n", "text/markdown")}
MANAGE = [
    ("post", f"{V}/documents", {"files": FILE}),
    ("post", f"{V}/documents/manual", {"json": {"title": "Deadline", "text": "Closes 15 Dec."}}),
    ("get", f"{V}/documents", {}),
    ("get", f"{V}/documents/1", {}),
    ("patch", f"{V}/documents/1", {"json": {"title": "New"}}),
    ("post", f"{V}/documents/1/reprocess", {}),
    ("post", f"{V}/documents/1/archive", {}),
    ("post", f"{V}/documents/1/restore", {}),
]
ADMIN_ONLY = [("delete", f"{V}/documents/1", {}), ("post", f"{V}/reembed", {})]
SEARCH = ("post", f"{V}/search", {"json": {"query": "online MBA fees and EMI"}})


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


@pytest.mark.parametrize(("method", "url", "kwargs"), [*MANAGE, *ADMIN_ONLY, SEARCH])
def test_login_required(client_as, method, url, kwargs):
    with client_as(None) as c:
        assert getattr(c, method)(url, **kwargs).status_code == 401


@pytest.mark.parametrize(("method", "url", "kwargs"), [*MANAGE, *ADMIN_ONLY])
def test_counsellors_cannot_manage_documents(client_as, method, url, kwargs):
    with client_as("counsellor") as c:
        assert getattr(c, method)(url, **kwargs).status_code == 403


@pytest.mark.parametrize(("method", "url", "kwargs"), ADMIN_ONLY)
def test_managers_cannot_delete_or_reembed(client_as, method, url, kwargs):
    with client_as("manager") as c:
        assert getattr(c, method)(url, **kwargs).status_code == 403


@pytest.mark.parametrize("role", ["counsellor", "manager", "admin"])
def test_every_role_can_search(client_as, monkeypatch, role):
    from app.services import kb_search

    seen = {}

    def fake_search(session, gateway, question, *, programme_code=None, limit=6):
        seen.update(question=question, programme=programme_code, limit=limit)
        result = kb_search.SearchResult(
            question, "online or mba", "words", "fake:fake", programme_code
        )
        result.hits.append(
            kb_search.Hit(
                1, 2, "Fees", "EMI from ₹6,700", None, "EMI options", 0.5, "NVU-OMBA", "en", None, 1
            )
        )
        return result

    monkeypatch.setattr(kb_search, "search", fake_search)
    with client_as(role) as c:
        response = c.post(
            f"{V}/search", json={"query": "online MBA fees", "programme_code": "nvu-omba"}
        )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["mode"] == "words" and body["results"][0]["section"] == "EMI options"
    assert seen == {"question": "online MBA fees", "programme": "NVU-OMBA", "limit": 6}


@pytest.mark.parametrize(
    "body",
    [
        {"query": "x"},
        {"query": "fees", "limit": 0},
        {"query": "fees", "limit": 21},
        {"query": "fees", "extra": 1},
    ],
)
def test_search_input_is_checked(client_as, body):
    with client_as("counsellor") as c:
        assert c.post(f"{V}/search", json=body).status_code == 422


@pytest.mark.parametrize(
    "body",
    [
        {"title": "", "text": "x"},
        {"title": "Ok", "text": ""},
        {"title": "Ok", "text": "x", "language": "english"},
    ],
)
def test_manual_fact_input_is_checked(client_as, body):
    with client_as("admin") as c:
        assert c.post(f"{V}/documents/manual", json=body).status_code == 422
