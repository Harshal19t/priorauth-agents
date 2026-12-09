"""Fixed-window rate limiting, counted in the database (D1 in production).

Each caller gets a counter per bucket and time window. Over the limit means
HTTP 429. The count is read after the increment, so concurrent requests can
only over-count, which is the safe direction.
"""

import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from priorauth.sqlstore import Db


@dataclass(frozen=True)
class RateResult:
    allowed: bool
    retry_after: int  # seconds until the window resets (0 when allowed)


class Limiter(Protocol):
    async def hit(self, key: str, limit: int, window_seconds: int) -> RateResult: ...


class RateLimiter:
    def __init__(self, db: Db, now: Callable[[], float] = time.time) -> None:
        self._db = db
        self._now = now

    async def hit(self, key: str, limit: int, window_seconds: int) -> RateResult:
        now = int(self._now())
        window = now // window_seconds
        ends = (window + 1) * window_seconds
        await self._db.execute(
            "INSERT INTO rate_limits (key, window, count, expires_at) VALUES (?, ?, 1, ?) "
            "ON CONFLICT(key, window) DO UPDATE SET count = count + 1",
            (key, window, ends),
        )
        row = await self._db.fetch_one(
            "SELECT count FROM rate_limits WHERE key = ? AND window = ?", (key, window)
        )
        count = int(str(row["count"])) if row else 1
        if count == 1:  # a new window began: tidy up expired rows
            await self._db.execute("DELETE FROM rate_limits WHERE expires_at < ?", (now,))
        if count > limit:
            return RateResult(allowed=False, retry_after=max(1, ends - now))
        return RateResult(allowed=True, retry_after=0)
