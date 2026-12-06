"""In-process sliding-window rate limiter for authentication endpoints (RLS-SEC-001 §6).

Limits are per client IP and per submitted user name, so both password spraying across
accounts and guessing against one account are slowed. In-process state is sufficient for the
single-process research deployment; a multi-process deployment needs a shared store
(documented in RLS-SEC-001).
"""

from __future__ import annotations

import threading
import time
from collections import deque


class RateLimiter:
    def __init__(self, limit: int, window_seconds: float) -> None:
        self.limit, self.window = limit, window_seconds
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def hit(self, *keys: str) -> float | None:
        """Record an attempt; returns seconds to wait if any key is over its limit."""
        now = time.monotonic()
        wait: float | None = None
        with self._lock:
            for key in keys:
                q = self._hits.setdefault(key, deque())
                while q and now - q[0] > self.window:
                    q.popleft()
                if len(q) >= self.limit:
                    wait = max(wait or 0.0, self.window - (now - q[0]))
            if wait is None:
                for key in keys:
                    self._hits[key].append(now)
            if len(self._hits) > 50_000:  # bound memory: drop keys idle for a whole window
                self._hits = {
                    k: v for k, v in self._hits.items() if v and now - v[-1] <= self.window
                }
        return wait
