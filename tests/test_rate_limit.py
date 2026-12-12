"""Unit tests for the S-012 in-memory booking rate limiter (``app/api/rate_limit.py``).

Covers the NFR-9 anti-abuse limiter: at most ``BOOKING_RATE_LIMIT`` booking attempts per key
(an IP address) per ``BOOKING_RATE_WINDOW`` (one hour), a sliding window that evicts entries
once they age out, per-key independence, and ``clear()`` for tests/fixtures. The limiter is
stdlib-only and stores a ``deque`` of attempt timestamps per key; the clock is never patched
because ``now`` is injected by the caller.
"""

from datetime import UTC, datetime, timedelta

import pytest

from app.api.rate_limit import (
    BOOKING_RATE_LIMIT,
    BOOKING_RATE_WINDOW,
    RateLimiter,
    booking_rate_limiter,
)

# Documentation-address placeholders (TEST-NET-3), stand-ins for the caller IP key — not
# real peers or credentials.
_IP_A = "203.0.113.7"
_IP_B = "203.0.113.8"

_T0 = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


@pytest.mark.req("NFR-9")
def test_rate_limiter_constants_and_singleton():
    assert BOOKING_RATE_LIMIT == 10
    assert BOOKING_RATE_WINDOW == timedelta(hours=1)
    assert isinstance(booking_rate_limiter, RateLimiter)


@pytest.mark.req("NFR-9")
def test_rate_limiter_11th_attempt_refused():
    limiter = RateLimiter()

    for _ in range(BOOKING_RATE_LIMIT):
        assert limiter.attempt(_IP_A, _T0) is True

    # The 11th attempt inside the same one-hour window is refused.
    assert limiter.attempt(_IP_A, _T0) is False
    # And the refusal is not recorded, so the next attempt is refused too.
    assert limiter.attempt(_IP_A, _T0) is False


@pytest.mark.req("NFR-9")
def test_rate_limiter_independent_per_key():
    limiter = RateLimiter()

    for _ in range(BOOKING_RATE_LIMIT):
        assert limiter.attempt(_IP_A, _T0) is True

    # A different key (a different caller IP) still has its own fresh budget.
    assert limiter.attempt(_IP_B, _T0) is True
    assert limiter.attempt(_IP_A, _T0) is False


@pytest.mark.req("NFR-9")
def test_rate_limiter_evicts_entries_after_window():
    limiter = RateLimiter()

    for _ in range(BOOKING_RATE_LIMIT):
        assert limiter.attempt(_IP_A, _T0) is True

    # One second before the window expires the entries still count.
    assert limiter.attempt(_IP_A, _T0 + BOOKING_RATE_WINDOW - timedelta(seconds=1)) is False

    # One second after the window expires every entry is pruned and the key is free again.
    assert limiter.attempt(_IP_A, _T0 + BOOKING_RATE_WINDOW + timedelta(seconds=1)) is True


@pytest.mark.req("NFR-9")
def test_rate_limiter_clear_resets():
    limiter = RateLimiter()

    for _ in range(BOOKING_RATE_LIMIT):
        assert limiter.attempt(_IP_A, _T0) is True

    limiter.clear()
    assert limiter.attempt(_IP_A, _T0) is True


@pytest.mark.req("NFR-9")
def test_rate_limiter_honours_custom_limit_and_window():
    limiter = RateLimiter(limit=2, window=timedelta(minutes=1))

    assert limiter.attempt(_IP_A, _T0) is True
    assert limiter.attempt(_IP_A, _T0) is True
    assert limiter.attempt(_IP_A, _T0) is False

    # One minute and a bit later the two entries have aged out.
    assert limiter.attempt(_IP_A, _T0 + timedelta(minutes=1, seconds=1)) is True
