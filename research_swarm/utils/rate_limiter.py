"""Per-provider async rate limiting (minimum spacing between requests)."""

from __future__ import annotations

import asyncio
import time


class RateLimiter:
    def __init__(self, rate_per_minute: float):
        self.interval = 60.0 / rate_per_minute if rate_per_minute > 0 else 0.0
        self._next = 0.0
        self._lock = asyncio.Lock()

    async def acquire(self) -> float:
        """Wait until a request is allowed. Returns seconds waited."""
        async with self._lock:
            now = time.monotonic()
            wait = max(0.0, self._next - now)
            self._next = max(now, self._next) + self.interval
        if wait:
            await asyncio.sleep(wait)
        return wait


class RateLimiterRegistry:
    def __init__(self) -> None:
        self._limiters: dict[str, RateLimiter] = {}

    def get(self, name: str, rate_per_minute: float) -> RateLimiter:
        if name not in self._limiters:
            self._limiters[name] = RateLimiter(rate_per_minute)
        return self._limiters[name]
