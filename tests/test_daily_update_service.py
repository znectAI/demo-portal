"""Daily-update counting service and repository queries (S1, issue-41).

Covers the interfaces ``app/service/daily_update.py`` exposes —
``local_day_bounds``, ``DailySummary`` and ``summarize`` — and the three
count queries it depends on in ``app/repository/appointments.py``
(``count_created_between``, ``count_created_cancelled_between``,
``count_scheduled_between``).

``summarize`` counts against a ``database_url`` and an explicit ``timezone``
(not the settings row), so these tests seed ``appointments`` rows directly and
assert the counts and the DST-correct local-day boundaries. The counts here are
the same shape AC1's email shows; the email itself is S4's concern.
"""

from datetime import UTC, datetime, timedelta

import pytest
import sqlalchemy as sa
from app.service.daily_update import local_day_bounds, summarize

from app.repository import tables
from app.repository.appointments import (
    count_created_between,
    count_created_cancelled_between,
    count_scheduled_between,
)
from app.service.times import local_to_utc

NEW_YORK = "America/New_York"


# A Booked appointment's start keeps it out of every count window and avoids the
# INV-1 unique-start index / exclusion constraint on Booked rows.
def _future_start(day: int) -> datetime:
    return datetime(2026, 12, day, 9, 0, tzinfo=UTC)


def _seed(
    url: str,
    reference: str,
    *,
    created_at: datetime,
    start_time: datetime,
    status: str = "Booked",
) -> None:
    with sa.create_engine(url).connect() as conn:
        with conn.begin():
            conn.execute(
                sa.insert(tables.appointments).values(
                    reference=reference,
                    start_time=start_time,
                    end_time=start_time + timedelta(minutes=30),
                    status=status,
                    customer_name="A. Customer",
                    customer_email="customer@example.com",
                    customer_phone=None,
                    note=None,
                    reminder_choice="15_min",
                    reminder_status="Pending",
                    created_at=created_at,
                    google_event_id=None,
                    google_sync_status="Pending",
                    flagged=False,
                )
            )


@pytest.fixture(autouse=True)
def _clean_appointments(applied_migrations):
    """Empty the appointments table before each test (global queries need isolation)."""
    with sa.create_engine(applied_migrations).connect() as conn:
        with conn.begin():
            conn.execute(sa.delete(tables.appointments))
    yield


# --------------------------------------------------------------------------- local_day_bounds


def _assert_aware_utc(value: datetime) -> None:
    assert value.utcoffset() == timedelta(0)


def test_local_day_bounds_utc():
    now = datetime(2026, 6, 9, 15, 30, tzinfo=UTC)

    previous_start, today_start, tomorrow_start = local_day_bounds(now, "UTC")

    assert previous_start == datetime(2026, 6, 8, 0, 0, tzinfo=UTC)
    assert today_start == datetime(2026, 6, 9, 0, 0, tzinfo=UTC)
    assert tomorrow_start == datetime(2026, 6, 10, 0, 0, tzinfo=UTC)
    for bound in (previous_start, today_start, tomorrow_start):
        _assert_aware_utc(bound)


@pytest.mark.req("UC-003.AC2")
def test_local_day_bounds_dst_correct_spring_forward():
    # America/New_York springs forward 2026-03-08 02:00→03:00, so 2026-03-08 is a
    # 23-hour local day: its midnight maps to EST (-5) and the following two to EDT (-4).
    now = datetime(2026, 3, 9, 11, 0, tzinfo=UTC)  # 07:00 local on Monday 9 March.

    previous_start, today_start, tomorrow_start = local_day_bounds(now, NEW_YORK)

    assert previous_start == datetime(2026, 3, 8, 5, 0, tzinfo=UTC)
    assert today_start == datetime(2026, 3, 9, 4, 0, tzinfo=UTC)
    assert tomorrow_start == datetime(2026, 3, 10, 4, 0, tzinfo=UTC)
    for bound in (previous_start, today_start, tomorrow_start):
        _assert_aware_utc(bound)
    # The previous local day really is 23 wall-clock hours across the transition.
    assert today_start - previous_start == timedelta(hours=23)


# --------------------------------------------------------------------------- summarize


def _seed_summary_tree(url: str) -> None:
    """Seed the deterministic AC1-shaped counts (see test below for the expected sums)."""
    # The previous local day (Monday 8 June): 5 Booked + 1 Cancelled.
    yesterday = [
        ("APT-0001", 9, "Booked", 21),
        ("APT-0002", 10, "Booked", 22),
        ("APT-0003", 11, "Booked", 23),
        ("APT-0004", 12, "Booked", 24),
        ("APT-0005", 13, "Booked", 25),
        ("APT-0006", 14, "Cancelled", 26),
    ]
    for reference, hour, status, start_day in yesterday:
        _seed(
            url,
            reference,
            created_at=local_to_utc(datetime(2026, 6, 8, hour, 0), NEW_YORK),
            start_time=_future_start(start_day),
            status=status,
        )

    # Eight more Booked rows created inside the 7-day window (2–7 June), so the
    # 7-day total is 14 → average 2.0.
    history = [
        ("APT-0007", 2, 10, 10),
        ("APT-0008", 2, 11, 11),
        ("APT-0009", 3, 10, 12),
        ("APT-0010", 4, 10, 13),
        ("APT-0011", 5, 10, 14),
        ("APT-0012", 6, 10, 15),
        ("APT-0013", 7, 10, 16),
        ("APT-0014", 7, 11, 17),
    ]
    for reference, day, hour, start_day in history:
        _seed(
            url,
            reference,
            created_at=local_to_utc(datetime(2026, 6, day, hour, 0), NEW_YORK),
            start_time=_future_start(start_day),
        )

    # One Booked appointment starting today, created earlier (outside the 7-day window).
    _seed(
        url,
        "APT-0015",
        created_at=local_to_utc(datetime(2026, 6, 1, 10, 0), NEW_YORK),
        start_time=local_to_utc(datetime(2026, 6, 9, 15, 0), NEW_YORK),
    )


@pytest.mark.req("UC-003.AC1")
def test_summarize_counts_booked_cancelled_average_and_scheduled(applied_migrations):
    _seed_summary_tree(applied_migrations)
    now = local_to_utc(datetime(2026, 6, 9, 7, 0), NEW_YORK)  # 07:00 local Tuesday 9 June.

    summary = summarize(applied_migrations, now, NEW_YORK)

    # The local previous day (8 June) is 04:00Z→04:00Z in EDT (-4).
    assert summary.period_start == datetime(2026, 6, 8, 4, 0, tzinfo=UTC)
    assert summary.period_end == datetime(2026, 6, 9, 4, 0, tzinfo=UTC)
    assert summary.booked == 6
    assert summary.cancelled == 1
    assert summary.seven_day_average == 2.0
    assert summary.scheduled_today == 1


def test_summarize_zero_counts_on_empty_day(applied_migrations):
    now = local_to_utc(datetime(2026, 6, 9, 7, 0), NEW_YORK)

    summary = summarize(applied_migrations, now, NEW_YORK)

    assert summary.booked == 0
    assert summary.cancelled == 0
    assert summary.seven_day_average == 0.0
    assert summary.scheduled_today == 0


# ------------------------------------------------------------------ repository count queries


_SINCE = datetime(2026, 6, 8, 4, 0, tzinfo=UTC)  # 8 June local midnight (EDT)
_UNTIL = datetime(2026, 6, 9, 4, 0, tzinfo=UTC)  # 9 June local midnight (EDT)


def test_count_created_between_counts_any_status(applied_migrations):
    _seed(
        applied_migrations,
        "APT-0101",
        created_at=datetime(2026, 6, 8, 12, 0, tzinfo=UTC),
        start_time=_future_start(1),
    )
    _seed(
        applied_migrations,
        "APT-0102",
        created_at=datetime(2026, 6, 8, 13, 0, tzinfo=UTC),
        start_time=_future_start(2),
        status="Cancelled",
    )
    _seed(  # outside the window — must not count
        applied_migrations,
        "APT-0103",
        created_at=datetime(2026, 6, 9, 5, 0, tzinfo=UTC),
        start_time=_future_start(3),
    )

    with sa.create_engine(applied_migrations).connect() as conn:
        assert count_created_between(conn, _SINCE, _UNTIL) == 2


def test_count_created_cancelled_between_counts_only_cancelled(applied_migrations):
    _seed(
        applied_migrations,
        "APT-0104",
        created_at=datetime(2026, 6, 8, 12, 0, tzinfo=UTC),
        start_time=_future_start(4),
        status="Cancelled",
    )
    _seed(
        applied_migrations,
        "APT-0105",
        created_at=datetime(2026, 6, 8, 13, 0, tzinfo=UTC),
        start_time=_future_start(5),
    )

    with sa.create_engine(applied_migrations).connect() as conn:
        assert count_created_cancelled_between(conn, _SINCE, _UNTIL) == 1


def test_count_scheduled_between_counts_booked_start_time(applied_migrations):
    today_start = datetime(2026, 6, 9, 9, 0, tzinfo=UTC)  # a Booked slot inside the window
    _seed(
        applied_migrations,
        "APT-0106",
        created_at=datetime(2026, 6, 1, 12, 0, tzinfo=UTC),
        start_time=today_start,
    )
    _seed(  # Cancelled slots free up the day — not scheduled, not counted
        applied_migrations,
        "APT-0107",
        created_at=datetime(2026, 6, 1, 12, 0, tzinfo=UTC),
        start_time=today_start + timedelta(hours=1),
        status="Cancelled",
    )
    _seed(  # Booked, but starting outside the window — not scheduled today
        applied_migrations,
        "APT-0108",
        created_at=datetime(2026, 6, 1, 12, 0, tzinfo=UTC),
        start_time=_future_start(6),
    )

    with sa.create_engine(applied_migrations).connect() as conn:
        assert count_scheduled_between(conn, today_start, today_start + timedelta(hours=2)) == 1
