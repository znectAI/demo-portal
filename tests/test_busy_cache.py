"""``BusyTimeCache`` (S2, issue-90) — the database-backed 5-minute free/busy store (ADR-004).

S-008 built the store as a per-process memory singleton; issue-90 moves it into the Postgres
``busy_cache`` table so the scheduler's busy-time poll and the api's slot list / Confirm fallback
share one value. Pinned here: ``BusyInterval`` is a frozen (start, end) pair, the TTL is 5
minutes, a value is fresh strictly inside the TTL and ``None`` at/after it, ``put`` overwrites,
``clear`` empties, a stale entry reads as absent from the database exactly as the in-memory store
did, and two ``BusyTimeCache`` instances over the same database see each other's writes
(UC-001.AC4).
"""

from dataclasses import FrozenInstanceError
from datetime import UTC, datetime, timedelta

import pytest
import sqlalchemy as sa

from app.repository import tables
from app.service.busy_cache import BUSY_CACHE_TTL, BusyInterval, BusyTimeCache

NOW = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
INTERVAL = BusyInterval(
    datetime(2026, 12, 1, 9, 0, tzinfo=UTC),
    datetime(2026, 12, 1, 10, 0, tzinfo=UTC),
)


@pytest.fixture(autouse=True)
def _clean_busy_cache(applied_migrations: str):
    with sa.create_engine(applied_migrations).connect() as conn:
        with conn.begin():
            conn.execute(sa.delete(tables.busy_cache))
    yield
    with sa.create_engine(applied_migrations).connect() as conn:
        with conn.begin():
            conn.execute(sa.delete(tables.busy_cache))


def test_busy_interval_is_frozen_start_end():
    assert {field.name for field in INTERVAL.__dataclass_fields__.values()} == {"start", "end"}
    with pytest.raises(FrozenInstanceError):
        INTERVAL.end = datetime(2026, 12, 1, 11, 0, tzinfo=UTC)


def test_busy_cache_ttl_is_five_minutes():
    assert BUSY_CACHE_TTL == timedelta(minutes=5)


def test_busy_time_cache_is_constructed_with_a_database_url(applied_migrations):
    # The shared store is per-database now, not a process singleton: the two sides of a
    # deployment build their own instance over the same URL.
    cache = BusyTimeCache(applied_migrations)
    assert cache.get(NOW) is None


def test_get_without_put_returns_none(applied_migrations):
    assert BusyTimeCache(applied_migrations).get(NOW) is None


@pytest.mark.req("ADR-004")
def test_put_then_get_is_fresh_inside_ttl_and_none_at_ttl(applied_migrations):
    cache = BusyTimeCache(applied_migrations)
    cache.put([INTERVAL], NOW)

    # Fresh: 0 seconds and just under 5 minutes after stamping.
    assert cache.get(NOW) == [INTERVAL]
    assert cache.get(NOW + timedelta(minutes=4, seconds=59)) == [INTERVAL]

    # At exactly the TTL it is stale (fresh means `now - stamped_at < TTL`), so the stale
    # entry reads as absent exactly as the in-memory store did.
    assert cache.get(NOW + timedelta(minutes=5)) is None


def test_put_overwrites_and_clear_resets(applied_migrations):
    other = BusyInterval(
        datetime(2026, 12, 2, 9, 0, tzinfo=UTC),
        datetime(2026, 12, 2, 10, 0, tzinfo=UTC),
    )
    cache = BusyTimeCache(applied_migrations)

    cache.put([INTERVAL], NOW)
    cache.put([other], NOW)
    assert cache.get(NOW) == [other]

    cache.clear()
    assert cache.get(NOW) is None


@pytest.mark.req("UC-001.AC4")
def test_separate_instances_over_the_same_database_see_each_other(applied_migrations):
    # Two processes (the scheduler's poll and the api's slot list) build separate instances;
    # the database is their only shared state.
    writer = BusyTimeCache(applied_migrations)
    reader = BusyTimeCache(applied_migrations)

    other = BusyInterval(
        datetime(2026, 12, 2, 9, 0, tzinfo=UTC),
        datetime(2026, 12, 2, 10, 0, tzinfo=UTC),
    )

    writer.put([INTERVAL], NOW)
    assert reader.get(NOW) == [INTERVAL]

    reader.put([other], NOW)
    assert writer.get(NOW) == [other]

    writer.clear()
    assert reader.get(NOW) is None
