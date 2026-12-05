"""Every kind of error comes back in the standard format, without leaking internals."""

from __future__ import annotations

import logging


def assert_error(response, status: int, code: str) -> dict:
    assert response.status_code == status, response.text
    body = response.json()
    assert set(body) == {"error"}
    error = body["error"]
    assert set(error) == {"code", "message", "details", "request_id"}
    assert error["code"] == code
    assert error["message"]
    assert error["request_id"] == response.headers["X-Request-ID"]
    return error


def test_unknown_url(client):
    error = assert_error(client.get("/no/such/page"), 404, "not_found")
    assert error["message"] == "This address does not exist."


def test_wrong_method(client):
    assert_error(client.delete("/health/live"), 405, "method_not_allowed")


def test_not_found_error(client):
    error = assert_error(client.get("/_test/missing"), 404, "not_found")
    assert error["message"] == "Thing 'x' was not found."


def test_conflict_error_with_details(client):
    error = assert_error(client.get("/_test/conflict-app"), 409, "conflict")
    assert error["details"] == {"field": "email"}


def test_database_constraint_becomes_generic_conflict(client, caplog):
    caplog.set_level(logging.WARNING, logger="app.errors")
    response = client.get("/_test/conflict-db")
    error = assert_error(response, 409, "conflict")
    assert "INSERT" not in response.text and "lq.lead" not in response.text
    assert "lead_crm_lead_id_key" not in response.text
    assert error["details"] is None
    assert any("Database constraint violated" in r.getMessage() for r in caplog.records)


def test_query_validation_lists_each_field(client):
    error = assert_error(client.get("/_test/items?count=0"), 422, "validation_error")
    assert error["details"][0]["field"] == "query.count"
    assert error["details"][0]["type"]


def test_missing_and_wrong_type_body_fields(client):
    error = assert_error(client.post("/_test/echo", json={"age": "old"}), 422, "validation_error")
    fields = {d["field"] for d in error["details"]}
    assert {"body.name", "body.age"} <= fields


def test_unexpected_crash_returns_safe_500(client, caplog):
    caplog.set_level(logging.ERROR, logger="app.errors")
    response = client.get("/_test/boom")
    error = assert_error(response, 500, "internal_error")
    assert "hunter2" not in response.text
    assert "SELECT" not in response.text and "Traceback" not in response.text
    assert "request ID" in error["message"]
    # Full details are logged on the server, with the same request ID
    logged = [r for r in caplog.records if r.name == "app.errors" and r.exc_info]
    assert logged, "the crash should be logged with its traceback"
    assert logged[0].request_id == error["request_id"]
