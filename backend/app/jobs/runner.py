"""Run one job safely: a Redis lock so two copies never overlap, and its status in Redis.

Status per job (hash  lqa:job:status:<name>):  last_started, last_finished, ok, summary,
error, duration_ms, runs, failures, skipped. The System status page shows it. Errors are kept
as the exception type and a short message only (never credentials or message text).
"""

from __future__ import annotations

import contextlib
import json
import logging
import time
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

logger = logging.getLogger("app.jobs")
# Our own error classes (and their subclasses): their messages never hold secrets
SAFE_ERRORS = frozenset({"AppError", "EmailError", "WhatsAppError"})
LOCK_PREFIX = "lqa:job:lock:"
STATUS_PREFIX = "lqa:job:status:"
# Releases the lock only if it is still ours (it may have expired and been taken by another run)
_RELEASE = (
    "if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('del', KEYS[1]) "
    "else return 0 end"
)


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _short_error(error: Exception) -> str:
    """Our own errors have safe messages; others (database, network) can contain addresses
    or values, so only their type is kept."""
    family = {cls.__name__ for cls in type(error).__mro__}
    if family & SAFE_ERRORS:
        return f"{type(error).__name__}: {str(error)[:200]}"
    return type(error).__name__


def run_job(
    redis_client, name: str, work: Callable[[], dict[str, Any]], *, lock_seconds: int
) -> dict:
    """Run `work` unless another copy holds the lock. Returns the recorded status."""
    token = uuid.uuid4().hex
    lock_key, status_key = LOCK_PREFIX + name, STATUS_PREFIX + name
    if not redis_client.set(lock_key, token, nx=True, ex=lock_seconds):
        redis_client.hincrby(status_key, "skipped", 1)
        return {"name": name, "skipped": True}
    started = time.monotonic()
    redis_client.hset(status_key, mapping={"last_started": _now(), "running": "1"})
    try:
        summary = work() or {}
        ok, error = True, ""
    except Exception as exc:  # noqa: BLE001 - recorded; the next run tries again
        summary, ok, error = {}, False, _short_error(exc)
        logger.warning("Job %s failed (%s)", name, type(exc).__name__)
    finally:
        with contextlib.suppress(Exception):  # the lock expires by itself anyway
            redis_client.eval(_RELEASE, 1, lock_key, token)
    status = {
        "last_finished": _now(),
        "running": "0",
        "ok": "1" if ok else "0",
        "summary": json.dumps(summary, default=str)[:1000],
        "error": error,
        "duration_ms": str(int((time.monotonic() - started) * 1000)),
    }
    redis_client.hset(status_key, mapping=status)
    redis_client.hincrby(status_key, "runs", 1)
    if not ok:
        redis_client.hincrby(status_key, "failures", 1)
    return {"name": name, **status}


def read_status(redis_client, name: str) -> dict[str, Any]:
    raw = redis_client.hgetall(STATUS_PREFIX + name) or {}
    data = {
        (k.decode() if isinstance(k, bytes) else k): (v.decode() if isinstance(v, bytes) else v)
        for k, v in raw.items()
    }
    summary = data.get("summary")
    try:
        parsed = json.loads(summary) if summary else None
    except ValueError:
        parsed = None
    return {
        "last_started": data.get("last_started"),
        "last_finished": data.get("last_finished"),
        "running": data.get("running") == "1",
        "ok": None if "ok" not in data else data.get("ok") == "1",
        "summary": parsed,
        "error": data.get("error") or None,
        "duration_ms": int(data["duration_ms"]) if data.get("duration_ms") else None,
        "runs": int(data.get("runs", 0)),
        "failures": int(data.get("failures", 0)),
        "skipped": int(data.get("skipped", 0)),
    }
