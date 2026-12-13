"""The 5-minute database-backed free/busy store (R-SRC-4, ADR-004).

S-008 built the store as a per-process memory singleton; issue-90 moved it into the
Postgres ``busy_cache`` table (repository ``app.repository.busy_cache``) so the scheduler
process's busy-time poll and the api process's slot list / Confirm fallback read the same
value. ``BusyTimeCache(database_url)`` owns the TTL and the ``BusyInterval`` type; the
repository owns the SQL (P-ADR-006 rule 4). A value is *fresh* strictly inside the TTL
(``now - stamped < TTL``) and stale at or after it, so a stale entry reads as absent
exactly as the in-memory store did. The table holds only each span's start and end
instants plus a freshness stamp — never event titles or ids.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta

from app.repository import busy_cache as busy_cache_repo
from app.repository import db

BUSY_CACHE_TTL = timedelta(minutes=5)


@dataclass(frozen=True)
class BusyInterval:
    """One busy span, both bounds UTC-aware instants."""

    start: datetime
    end: datetime


class BusyTimeCache:
    """A stamp-and-value store backed by the ``busy_cache`` table.

    Each process builds its own instance over the same ``database_url``; the table is the
    only shared state between the scheduler's poll and the api's readers.
    """

    def __init__(self, database_url: str) -> None:
        self._database_url = database_url

    def get(self, now: datetime) -> list[BusyInterval] | None:
        """Return the cached intervals while fresh, else ``None`` (empty cache or stale)."""
        with db.transaction(self._database_url) as conn:
            stamped_at, spans = busy_cache_repo.load(conn)
        if stamped_at is None:
            return None
        if now - stamped_at < BUSY_CACHE_TTL:
            return [BusyInterval(start=start, end=end) for start, end in spans]
        return None

    def put(self, intervals: list[BusyInterval], now: datetime) -> None:
        """Overwrite the cached intervals (wholesale replace) and stamp them with ``now``."""
        spans = [(interval.start, interval.end) for interval in intervals]
        with db.transaction(self._database_url) as conn:
            busy_cache_repo.replace(conn, spans, now)

    def clear(self) -> None:
        """Empty the store (drops both the value and its stamp)."""
        with db.transaction(self._database_url) as conn:
            busy_cache_repo.clear(conn)
