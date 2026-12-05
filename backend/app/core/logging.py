"""Logging setup: readable console lines in development, JSON lines in production.

- Every line carries the current request ID ("-" outside a request).
- Secrets are masked: passwords, tokens, API keys, Authorization headers become ***.
- Optional rotating log file (LOG_FILE).
- Uses only Python's built-in logging module.
"""

from __future__ import annotations

import json
import logging
import re
import sys
from datetime import UTC, datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import TYPE_CHECKING, Any

from app.core.request_context import get_request_id

if TYPE_CHECKING:
    from app.core.config import Settings

MASK = "***"

# Keys whose values are always masked (in extra fields and dicts)
_SENSITIVE_KEY = re.compile(
    r"(?i)(pass(word|wd)?|secret|token|api[_-]?key|authorization|cookie|credential)"
)
# key=value / key: value / "key": "value" patterns inside log messages
_SENSITIVE_IN_TEXT = re.compile(
    r"(?i)\b(password|passwd|pwd|secret|token|api[_-]?key|authorization)"
    r"(\"?\s*[:=]\s*\"?)"
    r"(Bearer\s+)?([^\s\"',;&]+)"
)
# Passwords inside connection URLs: scheme://user:password@host
_URL_PASSWORD = re.compile(r"(\w+://[^:/\s]+:)([^@\s]+)(@)")

# Attributes every LogRecord has; anything else was passed via extra={...}
_STANDARD_ATTRS = set(vars(logging.LogRecord("", 0, "", 0, "", (), None))) | {
    "message",
    "asctime",
    "request_id",
    "taskName",
}

CONSOLE_FORMAT = "%(asctime)s %(levelname)-7s [%(request_id)s] %(name)s: %(message)s"


def redact_text(text: str) -> str:
    """Mask secrets that appear inside free text."""
    text = _URL_PASSWORD.sub(lambda m: f"{m.group(1)}{MASK}{m.group(3)}", text)
    return _SENSITIVE_IN_TEXT.sub(
        lambda m: f"{m.group(1)}{m.group(2)}{m.group(3) or ''}{MASK}", text
    )


def redact_value(key: str, value: Any) -> Any:
    """Mask a value if its key looks sensitive; recurse into dicts and lists."""
    if _SENSITIVE_KEY.search(key):
        return MASK
    if isinstance(value, dict):
        return {k: redact_value(str(k), v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return type(value)(redact_value(key, v) for v in value)
    if isinstance(value, str):
        return redact_text(value)
    return value


class RequestIdFilter(logging.Filter):
    """Adds record.request_id (the current request's ID, or '-')."""

    def filter(self, record: logging.LogRecord) -> bool:
        if not getattr(record, "request_id", None):
            record.request_id = get_request_id() or "-"
        return True


class RedactFilter(logging.Filter):
    """Masks secrets in the message, its arguments and extra fields before output."""

    def filter(self, record: logging.LogRecord) -> bool:
        # Fill in the message first ("password=%s" % value), then mask the finished text.
        # Masking the template alone would break the placeholders.
        try:
            message = record.getMessage()
        except Exception:  # noqa: BLE001 - a broken log call must not break the app
            message = str(record.msg)
        record.msg = redact_text(message)
        record.args = None
        for key in list(vars(record)):
            if key not in _STANDARD_ATTRS:
                setattr(record, key, redact_value(key, getattr(record, key)))
        return True


class JsonFormatter(logging.Formatter):
    """One JSON object per line: easy for log tools to search and filter."""

    def format(self, record: logging.LogRecord) -> str:
        data: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, tz=UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "request_id": getattr(record, "request_id", "-"),
        }
        for key, value in vars(record).items():
            if key not in _STANDARD_ATTRS:
                data[key] = value
        if record.exc_info:
            data["exception"] = self.formatException(record.exc_info)
        return json.dumps(data, default=str, ensure_ascii=False)


def _make_formatter(log_format: str) -> logging.Formatter:
    if log_format == "json":
        return JsonFormatter()
    return logging.Formatter(CONSOLE_FORMAT)


def setup_logging(settings: Settings) -> None:
    """Configure the root logger. Safe to call more than once (e.g. with auto-reload)."""
    root = logging.getLogger()
    for handler in list(root.handlers):
        if getattr(handler, "_lq_handler", False):
            root.removeHandler(handler)
            handler.close()

    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stdout)]
    if settings.log_file:
        path = Path(settings.log_file)
        path.parent.mkdir(parents=True, exist_ok=True)
        handlers.append(
            RotatingFileHandler(path, maxBytes=5_000_000, backupCount=5, encoding="utf-8")
        )

    formatter = _make_formatter(settings.log_format)
    for handler in handlers:
        handler._lq_handler = True  # type: ignore[attr-defined]
        handler.setFormatter(formatter)
        handler.addFilter(RequestIdFilter())
        handler.addFilter(RedactFilter())
        root.addHandler(handler)
    root.setLevel(settings.log_level)

    # Uvicorn's own messages go through our handlers; its access log is replaced by ours
    for name in ("uvicorn", "uvicorn.error"):
        uv = logging.getLogger(name)
        uv.handlers.clear()
        uv.propagate = True
    access = logging.getLogger("uvicorn.access")
    access.handlers.clear()
    access.propagate = False
    access.disabled = True
