"""``BusyTimeCache`` (S1) — the 5-minute in-memory free/busy store (R-SRC-4).

S-008 builds the store that S-015 refreshes and S-010 falls back to; the slot list reads it.
Pinned here: ``BusyInterval`` is a frozen (start, end) pair, the TTL is 5 minutes, a value is
fresh strictly inside the TTL and ``None`` at/after it, ``put`` overwrites, ``clear`` empties,
and the module-level ``busy_cache`` singleton is the shared store of the right type.
"""

from dataclasses import FrozenInstanceError
from datetime import UTC, datetime, timedelta

import pytest
from app.service.busy_cache import BUSY_CACHE_TTL, BusyInterval, BusyTimeCache, busy_cache

from app.service import busy_cache as module

NOW = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
INTERVAL = BusyInterval(
    datetime(2026, 12, 1, 9, 0, tzinfo=UTC),
    datetime(2026, 12, 1, 10, 0, tzinfo=UTC),
)


@pytest.fixture(autouse=True)
def _clean_busy_cache():
    # The singleton is shared across tests; leave it empty on both sides.
    busy_cache.clear()
    yield
    busy_cache.clear()


def test_busy_interval_is_frozen_start_end():
    assert {field.name for field in INTERVAL.__dataclass_fields__.values()} == {"start", "end"}
    with pytest.raises(FrozenInstanceError):
        INTERVAL.end = datetime(2026, 12, 1, 11, 0, tzinfo=UTC)


def test_busy_cache_ttl_is_five_minutes():
    assert BUSY_CACHE_TTL == timedelta(minutes=5)


def test_get_without_put_returns_none():
    assert busy_cache.get(NOW) is None


def test_put_then_get_is_fresh_inside_ttl_and_none_at_ttl():
    busy_cache.put([INTERVAL], NOW)

    # Fresh: 0 seconds and just under 5 minutes after stamping.
    assert busy_cache.get(NOW) == [INTERVAL]
    assert busy_cache.get(NOW + timedelta(minutes=4, seconds=59)) == [INTERVAL]

    # At exactly the TTL, it is stale (fresh means `now - stamped < TTL`).
    assert busy_cache.get(NOW + timedelta(minutes=5)) is None


def test_put_overwrites_and_clear_resets():
    other = BusyInterval(
        datetime(2026, 12, 2, 9, 0, tzinfo=UTC),
        datetime(2026, 12, 2, 10, 0, tzinfo=UTC),
    )

    busy_cache.put([INTERVAL], NOW)
    busy_cache.put([other], NOW)
    assert busy_cache.get(NOW) == [other]

    busy_cache.clear()
    assert busy_cache.get(NOW) is None


def test_module_level_singleton_is_a_shared_busy_time_cache():
    # The plan's one shared store: a BusyTimeCache reachable as ``busy_cache`` and from the
    # module itself (S-010's fallback and S-015's refresh address it through this attribute).
    assert isinstance(busy_cache, BusyTimeCache)
    assert module.busy_cache is busy_cache
