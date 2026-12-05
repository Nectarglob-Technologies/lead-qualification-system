"""Paging parameters: defaults, limits and the standard 422 error."""

from __future__ import annotations

from fastapi.testclient import TestClient


def test_defaults(client):
    assert client.get("/_test/paged").json() == {"page": 1, "page_size": 50, "offset": 0}


def test_explicit_values(client):
    assert client.get("/_test/paged?page=3&page_size=20").json() == {
        "page": 3,
        "page_size": 20,
        "offset": 40,
    }


def test_default_comes_from_settings(build_app):
    with TestClient(build_app(page_size_default=10, page_size_max=30)) as c:
        assert c.get("/_test/paged").json()["page_size"] == 10
        assert c.get("/_test/paged?page_size=30").status_code == 200
        assert c.get("/_test/paged?page_size=31").status_code == 422


def test_page_zero_is_rejected(client):
    response = client.get("/_test/paged?page=0")
    assert response.status_code == 422
    assert response.json()["error"]["details"][0]["field"] == "query.page"


def test_page_size_above_maximum_is_rejected(client):
    response = client.get("/_test/paged?page_size=500")
    assert response.status_code == 422
    detail = response.json()["error"]["details"][0]
    assert detail["field"] == "query.page_size"
    assert "100" in detail["message"]


def test_non_numeric_page_is_rejected(client):
    assert client.get("/_test/paged?page=abc").status_code == 422
