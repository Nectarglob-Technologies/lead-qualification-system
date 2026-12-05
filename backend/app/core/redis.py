"""One shared Memurai / Redis client for the application.

Used by the health checks now, and later by background jobs and rate limiting.
The client keeps a small pool of connections; it connects lazily on first use.
"""

from __future__ import annotations

from functools import lru_cache

import redis

from app.core.config import get_settings


@lru_cache
def get_redis() -> redis.Redis:
    return redis.Redis.from_url(
        get_settings().redis_url,
        socket_connect_timeout=2,
        socket_timeout=2,
        health_check_interval=30,
        decode_responses=True,
    )


def close_redis() -> None:
    """Close the shared client if it was created (called at application shutdown)."""
    if get_redis.cache_info().currsize:
        get_redis().close()
        get_redis.cache_clear()
