"""Request IDs on every response and in the access log; secrets masked in log output."""

from __future__ import annotations

import io
import json
import logging

from fastapi.testclient import TestClient

from app.core.logging import JsonFormatter, RedactFilter, RequestIdFilter


def test_request_id_is_generated(client):
    response = client.get("/health/live")
    request_id = response.headers["X-Request-ID"]
    assert len(request_id) == 32
    assert client.get("/health/live").headers["X-Request-ID"] != request_id


def test_safe_incoming_request_id_is_reused(client):
    response = client.get("/health/live", headers={"X-Request-ID": "provider-abc-123"})
    assert response.headers["X-Request-ID"] == "provider-abc-123"


def test_unsafe_incoming_request_id_is_replaced(client):
    response = client.get("/health/live", headers={"X-Request-ID": "bad id <script>"})
    assert response.headers["X-Request-ID"] != "bad id <script>"
    assert len(response.headers["X-Request-ID"]) == 32


def test_access_log_line_per_request(client, caplog):
    caplog.set_level(logging.INFO, logger="app.access")
    response = client.get("/health/live", headers={"X-Request-ID": "trace-1"})
    records = [r for r in caplog.records if r.name == "app.access"]
    assert records, "expected an access log line"
    record = records[-1]
    assert record.request_id == "trace-1"
    assert record.method == "GET" and record.path == "/health/live"
    assert record.status == response.status_code == 200
    assert record.duration_ms >= 0


def test_access_log_records_500_status(client, caplog):
    caplog.set_level(logging.INFO, logger="app.access")
    client.get("/_test/boom")
    record = [r for r in caplog.records if r.name == "app.access"][-1]
    assert record.status == 500


def test_secrets_masked_and_request_id_in_json_log_output(build_app):
    """End to end: a log line written during a request, through our filters and JSON format."""
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter())
    handler.addFilter(RequestIdFilter())
    handler.addFilter(RedactFilter())
    logger = logging.getLogger("app.test")
    logger.addHandler(handler)
    try:
        with TestClient(build_app(log_format="json")) as c:
            c.get("/_test/log", headers={"X-Request-ID": "json-trace-7"})
    finally:
        logger.removeHandler(handler)
    lines = [json.loads(line) for line in stream.getvalue().splitlines() if line.strip()]
    entry = next(line for line in lines if "calling provider" in line["message"])
    assert "abc123" not in entry["message"]
    assert entry["request_id"] == "json-trace-7"
