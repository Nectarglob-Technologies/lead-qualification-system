"""Simple rate limiter in Memurai / Redis (fixed one-minute windows, or any window length).

    result = hit("login:203.0.113.5", limit=10, window_seconds=60)
    if not result.allowed: ...  # tell the caller to wait result.retry_after seconds

If Memurai is unreachable the request is ALLOWED (and a warning is logged): logins must not
stop working because the cache is down. Account lockout still protects against guessing.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger("app.rate_limit")

KEY_PREFIX = "lq:rl:"


@dataclass(frozen=True)
class RateLimitResult:
    allowed: bool
    count: int
    limit: int
    retry_after: int  # seconds until the current window ends


def hit(
    key: str,
    limit: int,
    window_seconds: int = 60,
    client: Any | None = None,
    now: float | None = None,
) -> RateLimitResult:
    """Count one attempt for `key` and say whether it is within the limit."""
    current = now if now is not None else time.time()
    window = int(current // window_seconds)
    retry_after = max(1, window_seconds - int(current % window_seconds))
    redis_key = f"{KEY_PREFIX}{key}:{window}"
    try:
        if client is None:
            from app.core.redis import get_redis

            client = get_redis()
        pipe = client.pipeline()
        pipe.incr(redis_key)
        pipe.expire(redis_key, window_seconds + 5)
        count = int(pipe.execute()[0])
    except Exception as exc:  # noqa: BLE001 - fail open, see module docstring
        logger.warning("Rate limiter unavailable (%s); allowing request", type(exc).__name__)
        return RateLimitResult(True, 0, limit, retry_after)
    return RateLimitResult(count <= limit, count, limit, retry_after)
