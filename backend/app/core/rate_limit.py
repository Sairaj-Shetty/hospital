"""Simple in-memory sliding-window rate limiter.

Kept dependency-free on purpose: it is per-process (fine for a single
uvicorn worker / local deployment) and trivially testable. For multi-node
production, swap the backend for Redis — the interface stays the same.
"""

from __future__ import annotations

import threading
import time
from collections import defaultdict, deque
from typing import Deque, Dict, Tuple

from backend.app.exceptions import RateLimitError


class SlidingWindowRateLimiter:
    """Allow at most `limit` hits per `window_seconds` per key."""

    def __init__(self, limit: int, window_seconds: int = 60):
        self.limit = limit
        self.window_seconds = window_seconds
        self._hits: Dict[Tuple[str, str], Deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, key: str, route: str = "") -> None:
        """Raise RateLimitError when the caller exceeded the limit."""
        now = time.monotonic()
        bucket_key = (key, route)
        with self._lock:
            hits = self._hits[bucket_key]
            cutoff = now - self.window_seconds
            while hits and hits[0] <= cutoff:
                hits.popleft()
            if len(hits) >= self.limit:
                retry_in = int(self.window_seconds - (now - hits[0])) + 1
                raise RateLimitError(
                    f"Rate limit exceeded. Try again in {retry_in} seconds.",
                    retry_after=retry_in,
                )
            hits.append(now)

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()
