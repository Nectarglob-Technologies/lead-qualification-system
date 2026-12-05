"""Cost of AI calls in INR, and the optional daily spending cap.

Prices come from settings (INR per 1 million tokens, copied from your Azure pricing page).
The day's spend is kept in Memurai under lq:ai:spend:<YYYYMMDD>, using the India date.
If Memurai is unreachable the cap cannot be checked: calls are allowed and a warning is logged
(the same choice as the login rate limiter), so AI features do not stop because the cache is down.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

logger = logging.getLogger("app.ai.cost")

MILLION = Decimal(1_000_000)
FOUR_PLACES = Decimal("0.0001")  # same precision as lq.ai_analysis.cost_inr numeric(10,4)
IST = timezone(timedelta(hours=5, minutes=30))  # fixed offset: no tzdata needed on Windows
KEY_PREFIX = "lq:ai:spend:"
KEY_TTL_SECONDS = 3 * 24 * 3600


def cost_inr(
    tokens_in: int, tokens_out: int, price_in: Decimal, price_out: Decimal = Decimal(0)
) -> Decimal:
    """INR cost for one call; prices are per 1 million tokens."""
    total = (Decimal(tokens_in) * price_in + Decimal(tokens_out) * price_out) / MILLION
    return total.quantize(FOUR_PLACES, rounding=ROUND_HALF_UP)


def india_day(now: datetime | None = None) -> str:
    moment = now or datetime.now(UTC)
    return moment.astimezone(IST).strftime("%Y%m%d")


class DailyBudget:
    """Daily INR cap. limit=None means no cap (spend is still counted when Memurai is up)."""

    def __init__(
        self,
        limit: Decimal | None,
        client: Any | None = None,
        now: Any | None = None,
    ) -> None:
        self.limit = limit
        self._client = client
        self._now = now  # callable returning a datetime (tests)

    def _redis(self):
        if self._client is None:
            from app.core.redis import get_redis

            self._client = get_redis()
        return self._client

    def _key(self) -> str:
        return KEY_PREFIX + india_day(self._now() if self._now else None)

    def spent_today(self) -> Decimal | None:
        """Today's spend, or None if Memurai cannot be reached."""
        try:
            value = self._redis().get(self._key())
        except Exception as exc:  # noqa: BLE001
            logger.warning("AI budget: Memurai unavailable (%s)", type(exc).__name__)
            return None
        return Decimal(str(value)) if value is not None else Decimal(0)

    def check(self) -> None:
        """Raise AIError('budget_exceeded') when today's cap is already reached."""
        if self.limit is None:
            return
        spent = self.spent_today()
        if spent is None:
            return  # fail open, see module docstring
        if spent >= self.limit:
            from app.ai.errors import AIError

            now = (self._now() if self._now else datetime.now(UTC)).astimezone(IST)
            midnight = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
            raise AIError(
                "budget_exceeded",
                f"spent {spent} of {self.limit} INR today",
                retry_after=(midnight - now).total_seconds(),
            )

    def add(self, amount: Decimal) -> None:
        """Count spend for today (ignored when zero or when Memurai is down)."""
        if amount <= 0:
            return
        try:
            client = self._redis()
            key = self._key()
            pipe = client.pipeline()
            pipe.incrbyfloat(key, float(amount))
            pipe.expire(key, KEY_TTL_SECONDS)
            pipe.execute()
        except Exception as exc:  # noqa: BLE001
            logger.warning("AI budget: could not record spend (%s)", type(exc).__name__)
