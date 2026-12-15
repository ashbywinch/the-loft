"""A small fixed-window rate limiter for the sign-in endpoints."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable


class RateLimiter:
    """At most `max_requests` requests per client in each window."""

    MAX_REQUESTS = 20
    WINDOW_SECONDS = 60.0

    def __init__(
        self,
        *,
        max_requests: int = MAX_REQUESTS,
        window_seconds: float = WINDOW_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.max_requests: int = max_requests
        self.window_seconds: float = window_seconds
        self.clock: Callable[[], float] = clock
        self._lock: threading.RLock = threading.RLock()
        self._windows: dict[str, tuple[float, int]] = {}

    def allow(self, key: str) -> bool:
        """Count one request for the key; False once the window is full."""
        now = self.clock()
        with self._lock:
            self._prune(now)
            reset_at, count = self._windows.get(key, (now + self.window_seconds, 0))
            if count >= self.max_requests:
                return False
            self._windows[key] = (reset_at, count + 1)
            return True

    def _prune(self, now: float) -> None:
        stale = [key for key, (reset_at, _) in self._windows.items() if reset_at <= now]
        for key in stale:
            self._windows.pop(key, None)
