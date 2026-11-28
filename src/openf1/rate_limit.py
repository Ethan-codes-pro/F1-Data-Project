"""Dual sliding-window limiter: 3 requests/second and 30 requests/minute by default."""

from __future__ import annotations

import logging
import threading
import time
from collections import deque
from collections.abc import Callable

logger = logging.getLogger(__name__)


class DualWindowRateLimiter:
    """Blocks until both the 1-second and 60-second windows have spare capacity.

    Permits are counted only when ``wait`` returns, which is immediately before an HTTP call.
    Cache hits must not call ``wait``.
    """

    def __init__(
        self,
        per_second: int = 3,
        per_minute: int = 30,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if per_second < 1 or per_minute < 1:
            raise ValueError("Rate limits must be at least 1")
        self.per_second = per_second
        self.per_minute = per_minute
        self._clock = clock
        self._sleep = sleep
        self._lock = threading.Lock()
        self._second: deque[float] = deque()
        self._minute: deque[float] = deque()
        self.total_acquired = 0
        self.total_wait_seconds = 0.0

    def wait(self) -> None:
        while True:
            with self._lock:
                now = self._clock()
                self._prune(now)
                delay = 0.0
                if len(self._second) >= self.per_second:
                    delay = max(delay, self._second[0] + 1.0 - now)
                if len(self._minute) >= self.per_minute:
                    delay = max(delay, self._minute[0] + 60.0 - now)
                if delay <= 0:
                    self._second.append(now)
                    self._minute.append(now)
                    self.total_acquired += 1
                    return
                self.total_wait_seconds += delay
            logger.debug("rate limit sleeping %.3fs", delay)
            self._sleep(delay)

    def pause(self, seconds: float) -> None:
        """Sleep without taking a rate-limit permit. Used for Retry-After."""
        if seconds > 0:
            self._sleep(seconds)

    def snapshot(self) -> dict[str, float | int]:
        with self._lock:
            now = self._clock()
            self._prune(now)
            return {
                "last_second": len(self._second),
                "last_minute": len(self._minute),
                "total_acquired": self.total_acquired,
                "total_wait_seconds": round(self.total_wait_seconds, 3),
            }

    def _prune(self, now: float) -> None:
        while self._second and now - self._second[0] >= 1.0:
            self._second.popleft()
        while self._minute and now - self._minute[0] >= 60.0:
            self._minute.popleft()
