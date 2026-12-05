"""Request IDs, secret masking and log formats (no FastAPI or database needed)."""

from __future__ import annotations

import json
import logging

import pytest

from app.core import logging as app_logging
from app.core.config import Settings
from app.core.logging import (
    MASK,
    JsonFormatter,
    RedactFilter,
    RequestIdFilter,
    redact_text,
    redact_value,
    setup_logging,
)
from app.core.request_context import (
    get_request_id,
    new_request_id,
    reset_request_id,
    sanitize_request_id,
    set_request_id,
)


# ---------- request IDs ----------
def test_new_request_ids_are_unique_hex():
    a, b = new_request_id(), new_request_id()
    assert a != b
    assert len(a) == 32 and int(a, 16) >= 0


@pytest.mark.parametrize("value", ["abc-123", "req_1.2", "A" * 64, "6f1c2e0b9d4a4c4e"])
def test_safe_incoming_ids_are_kept(value):
    assert sanitize_request_id(value) == value


@pytest.mark.parametrize("value", [None, "", "A" * 65, "has space", "x\ny", "<script>", "a;b"])
def test_unsafe_incoming_ids_are_rejected(value):
    assert sanitize_request_id(value) is None


def test_request_id_is_set_and_reset():
    assert get_request_id() is None
    token = set_request_id("req-1")
    assert get_request_id() == "req-1"
    reset_request_id(token)
    assert get_request_id() is None


# ---------- masking ----------
@pytest.mark.parametrize(
    ("text", "secret"),
    [
        ("login failed password=hunter2 for user", "hunter2"),
        ('{"password": "hunter2"}', "hunter2"),
        ("Authorization: Bearer eyJhbGciOi.abc.def", "eyJhbGciOi.abc.def"),
        ("api_key=sk-12345 sent", "sk-12345"),
        ("token: abc123", "abc123"),
        ("postgresql+psycopg://lq_app:S3cret!@localhost:5432/db", "S3cret!"),
    ],
)
def test_secrets_in_text_are_masked(text, secret):
    masked = redact_text(text)
    assert secret not in masked
    assert MASK in masked


def test_normal_text_is_unchanged():
    text = "GET /api/v1/programmes 200 12.3ms"
    assert redact_text(text) == text


def test_sensitive_keys_are_masked_recursively():
    data = {
        "user": "anjali",
        "password": "x",
        "nested": {"api_key": "y", "ok": 1},
        "list": [{"token": "z"}],
    }
    assert redact_value("payload", data) == {
        "user": "anjali",
        "password": MASK,
        "nested": {"api_key": MASK, "ok": 1},
        "list": [{"token": MASK}],
    }


# ---------- log records ----------
def make_record(msg="hello", args=(), **extra) -> logging.LogRecord:
    record = logging.LogRecord("app.test", logging.INFO, __file__, 1, msg, args, None)
    for key, value in extra.items():
        setattr(record, key, value)
    return record


def test_request_id_filter_uses_current_request():
    record = make_record()
    RequestIdFilter().filter(record)
    assert record.request_id == "-"

    token = set_request_id("req-42")
    try:
        record = make_record()
        RequestIdFilter().filter(record)
        assert record.request_id == "req-42"
    finally:
        reset_request_id(token)


def test_redact_filter_masks_message_args_and_extras():
    record = make_record("password=%s and %s", ("secret1", "plain"), api_key="k-1", path="/x")
    RedactFilter().filter(record)
    assert record.getMessage() == "password=*** and plain"
    assert record.api_key == MASK
    assert record.path == "/x"


def test_broken_log_call_does_not_raise():
    record = make_record("value %s %s", ("only-one",))
    assert RedactFilter().filter(record) is True
    assert "value" in record.getMessage()


def test_json_formatter_outputs_one_json_object():
    record = make_record("done %s", ("ok",), status=200, duration_ms=12.5)
    RequestIdFilter().filter(record)
    data = json.loads(JsonFormatter().format(record))
    assert data["message"] == "done ok"
    assert data["level"] == "INFO"
    assert data["logger"] == "app.test"
    assert data["request_id"] == "-"
    assert data["status"] == 200 and data["duration_ms"] == 12.5
    assert data["ts"].endswith("+00:00")


def test_setup_logging_is_idempotent(tmp_path):
    settings = Settings(_env_file=None, log_file=str(tmp_path / "logs" / "app.log"))
    root = logging.getLogger()
    setup_logging(settings)
    setup_logging(settings)
    ours = [h for h in root.handlers if getattr(h, "_lq_handler", False)]
    assert len(ours) == 2  # console + file, not duplicated
    logging.getLogger("app.test").info("written to file password=abc")
    for h in ours:
        h.flush()
    content = (tmp_path / "logs" / "app.log").read_text(encoding="utf-8")
    assert "written to file" in content and "abc" not in content
    assert logging.getLogger("uvicorn.access").disabled is True
    # leave logging clean for other tests
    for h in ours:
        root.removeHandler(h)
        h.close()


def test_console_format_contains_request_id():
    assert "%(request_id)s" in app_logging.CONSOLE_FORMAT
