"""In-memory sliding-window booking rate limiter (S-012, NFR-9).

At most ``BOOKING_RATE_LIMIT`` booking attempts per key (the caller IP) per
``BOOKING_RATE_WINDOW`` (one hour), consistent with the single-process assumption
in ``specs/architecture/overview.md``. Each key keeps a ``deque`` of attempt
timestamps; entries that age out of the window are pruned on the next attempt.
The clock is injected by the caller (``now``), so tests never patch time, and
``clear()`` empties every key for tests and fixtures.

This module is stdlib-only: no FastAPI, no HTTP client, no database — it sits in
``app.api`` purely as the route-building helper the Confirm route calls.
"""

from collections import deque
from datetime import datetime, timedelta

BOOKING_RATE_LIMIT = 10
BOOKING_RATE_WINDOW = timedelta(hours=1)


class RateLimiter:
    """Sliding-window limiter: ``limit`` allowed attempts per key per ``window``."""

    def __init__(
        self,
        *,
        limit: int = BOOKING_RATE_LIMIT,
        window: timedelta = BOOKING_RATE_WINDOW,
    ) -> None:
        self._limit = limit
        self._window = window
        self._attempts: dict[str, deque[datetime]] = {}

    def attempt(self, key: str, now: datetime) -> bool:
        """Record an attempt for ``key``, returning ``True`` while under the limit.

        Entries at or older than one window before ``now`` are pruned first. When
        the window already holds ``limit`` attempts the call returns ``False`` and
        does not record ``now``.
        """
        attempts = self._attempts.get(key)
        if attempts is None:
            attempts = deque()
            self._attempts[key] = attempts

        cutoff = now - self._window
        while attempts and attempts[0] <= cutoff:
            attempts.popleft()

        if len(attempts) < self._limit:
            attempts.append(now)
            return True
        return False

    def clear(self) -> None:
        """Drop every key's recorded attempts (tests/fixtures)."""
        self._attempts.clear()


booking_rate_limiter = RateLimiter()
