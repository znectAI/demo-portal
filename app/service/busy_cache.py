"""The 5-minute in-memory free/busy store (R-SRC-4).

S-008 builds the store that the slot list reads, S-010's confirm re-check falls back to and
S-015's poll refreshes. It is deliberately a plain time-bounded store — no ``httpx`` and no
``app.integrations`` import, so the service layer owns it without dragging in the HTTP owner.
A value is *fresh* strictly inside the TTL (``now - stamped < TTL``) and stale at or after it.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta

BUSY_CACHE_TTL = timedelta(minutes=5)


@dataclass(frozen=True)
class BusyInterval:
    """One busy span, both bounds UTC-aware instants."""

    start: datetime
    end: datetime


class BusyTimeCache:
    """A stamp-and-value slot holding the latest free/busy result until it ages out."""

    def __init__(self) -> None:
        self._intervals: list[BusyInterval] | None = None
        self._stamped: datetime | None = None

    def get(self, now: datetime) -> list[BusyInterval] | None:
        """Return the cached intervals while fresh, else ``None`` (empty cache or stale)."""
        if self._intervals is None or self._stamped is None:
            return None
        if now - self._stamped < BUSY_CACHE_TTL:
            return list(self._intervals)
        return None

    def put(self, intervals: list[BusyInterval], now: datetime) -> None:
        """Overwrite the cached intervals and stamp them with ``now``."""
        self._intervals = list(intervals)
        self._stamped = now

    def clear(self) -> None:
        """Empty the store (drops both the value and its stamp)."""
        self._intervals = None
        self._stamped = None


busy_cache = BusyTimeCache()
