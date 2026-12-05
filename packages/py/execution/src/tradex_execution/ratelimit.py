"""Token buckets: stay under the broker's request limit and the hard orders-per-minute cap."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable


class RateLimitedError(RuntimeError):
    """No token within the allowed wait."""


class TokenBucket:
    def __init__(
        self,
        rate_per_minute: float,
        *,
        burst: int | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if rate_per_minute <= 0:
            raise ValueError("rate must be > 0")
        self._rate = rate_per_minute / 60.0  # tokens per second
        self._capacity: float = burst if burst is not None else max(1, int(rate_per_minute // 6))
        self._tokens: float = self._capacity
        self._clock = clock
        self._sleep = sleep
        self._last = clock()
        self._lock = threading.Lock()

    def _refill(self) -> None:
        now = self._clock()
        self._tokens = min(self._capacity, self._tokens + (now - self._last) * self._rate)
        self._last = now

    def try_acquire(self) -> bool:
        with self._lock:
            self._refill()
            if self._tokens >= 1:
                self._tokens -= 1
                return True
            return False

    def acquire(self, max_wait: float) -> None:
        """Wait (up to ``max_wait`` seconds) for a token, else raise RateLimitedError."""
        waited = 0.0
        while not self.try_acquire():
            with self._lock:
                need = (1 - self._tokens) / self._rate
            if waited + need > max_wait:
                raise RateLimitedError(f"no request slot within {max_wait}s")
            self._sleep(need)
            waited += need
