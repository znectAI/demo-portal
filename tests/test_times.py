"""``local_to_utc`` (S1) — the single DST-aware local→UTC conversion (R-RULE-9, INV-2).

Every later surface (slot grid, booking, reminders, Google writes) reuses this one helper,
so it is pinned here across the two Amsterdam DST transitions: winter stays at UTC+1 and
summer shifts to UTC+2. The result must be an *aware UTC* datetime — not merely the same
instant in another zone — so each test also asserts the UTC offset is zero.
"""

from datetime import UTC, datetime, timedelta

import pytest

from app.service.times import local_to_utc

AMSTERDAM = "Europe/Amsterdam"


@pytest.mark.req("INV-2")
@pytest.mark.parametrize(
    ("naive", "expected_utc"),
    [
        # Winter (CET, UTC+1): 10:00 local is 09:00Z.
        (datetime(2026, 12, 1, 10, 0), datetime(2026, 12, 1, 9, 0, tzinfo=UTC)),
        # Summer (CEST, UTC+2): 10:00 local is 08:00Z.
        (datetime(2026, 7, 1, 10, 0), datetime(2026, 7, 1, 8, 0, tzinfo=UTC)),
    ],
)
def test_local_to_utc_returns_aware_utc(naive, expected_utc):
    result = local_to_utc(naive, AMSTERDAM)
    assert result == expected_utc
    # The contract is an aware *UTC* equivalent, not merely the same instant.
    assert result.utcoffset() == timedelta(0)


@pytest.mark.req("INV-2")
def test_local_to_utc_across_spring_forward_boundary():
    # Clocks jump 02:00→03:00 on 2026-03-29: before the gap is CET (+1), after is CEST (+2).
    before = local_to_utc(datetime(2026, 3, 29, 1, 30), AMSTERDAM)
    after = local_to_utc(datetime(2026, 3, 29, 3, 30), AMSTERDAM)

    assert before == datetime(2026, 3, 29, 0, 30, tzinfo=UTC)
    assert before.utcoffset() == timedelta(0)
    assert after == datetime(2026, 3, 29, 1, 30, tzinfo=UTC)
    assert after.utcoffset() == timedelta(0)


@pytest.mark.req("INV-2")
def test_local_to_utc_across_fall_back_boundary():
    # Clocks fall back 03:00→02:00 on 2026-10-25: before it is CEST (+2), after it CET (+1).
    day_before = local_to_utc(datetime(2026, 10, 24, 10, 0), AMSTERDAM)
    day_of = local_to_utc(datetime(2026, 10, 25, 10, 0), AMSTERDAM)

    assert day_before == datetime(2026, 10, 24, 8, 0, tzinfo=UTC)
    assert day_before.utcoffset() == timedelta(0)
    assert day_of == datetime(2026, 10, 25, 9, 0, tzinfo=UTC)
    assert day_of.utcoffset() == timedelta(0)
