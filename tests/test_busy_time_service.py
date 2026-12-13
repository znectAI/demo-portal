"""Busy-time poll service (S1) — ``flag_affected`` and ``poll`` (UC-005.AC5, P7).

Covers ``app.service.busy_time``: the 30-day window, the pure ``flag_affected``
coverage-based exclusion (a busy interval fully covered by the merged own-event spans of
the ``google_event_id``-bearing Booked appointments flags nothing; any other interval flags
every Booked appointment it overlaps, de-duped in appointment order), and ``poll``, which
loads the upcoming Booked appointments, reads the next ``BUSY_WINDOW`` from the reader,
caches the fresh intervals, and flags each affected reference in its own transaction — with
no email rows written (C-4). A ``None`` reader sets ``read_failed`` and leaves both the cache
and the flags untouched (R-INT-7 / P7).
"""

from datetime import UTC, datetime, timedelta

import pytest
import sqlalchemy as sa

from app.canonical import (
    Appointment,
    AppointmentStatus,
    GoogleSyncStatus,
    ReminderChoice,
    ReminderStatus,
)
from app.repository import tables
from app.repository.appointments import insert_appointment
from app.service import busy_time
from app.service.busy_cache import BusyInterval, BusyTimeCache

# A Friday afternoon (EX-WEB-4's "Friday 4 December"), all instants aware UTC.
FRIDAY_14 = datetime(2026, 12, 4, 14, 0, tzinfo=UTC)
NOW = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)


def _appointment(
    reference: str,
    start_time: datetime,
    *,
    event_id: str | None = None,
    end_time: datetime | None = None,
    status: AppointmentStatus = AppointmentStatus.BOOKED,
) -> Appointment:
    """A canonical appointment with deterministic defaults; ``event_id`` drives sync state."""
    return Appointment(
        reference=reference,
        start_time=start_time,
        end_time=end_time if end_time is not None else start_time + timedelta(minutes=30),
        status=status,
        customer_name="A. Customer",
        customer_email="customer@example.com",
        customer_phone=None,
        note=None,
        reminder_choice=ReminderChoice.FIFTEEN_MIN,
        reminder_status=ReminderStatus.PENDING,
        created_at=datetime(2026, 11, 1, tzinfo=UTC),
        google_event_id=event_id,
        google_sync_status=GoogleSyncStatus.SYNCED if event_id else GoogleSyncStatus.PENDING,
        flagged=False,
    )


def _insert(url: str, appointment: Appointment) -> None:
    with sa.create_engine(url).connect() as conn:
        with conn.begin():
            insert_appointment(conn, appointment)


def _row(url: str, reference: str) -> dict:
    with sa.create_engine(url).connect() as conn:
        return dict(
            conn.execute(
                sa.select(tables.appointments).where(tables.appointments.c.reference == reference)
            )
            .mappings()
            .one()
        )


def _count(url: str, table) -> int:
    with sa.create_engine(url).connect() as conn:
        return conn.execute(sa.select(sa.func.count()).select_from(table)).scalar_one()


@pytest.fixture(autouse=True)
def _clean_busy_cache(applied_migrations):
    """The busy cache is a shared table; leave it empty on both sides of each test."""
    with sa.create_engine(applied_migrations).connect() as conn:
        with conn.begin():
            conn.execute(sa.delete(tables.busy_cache))
    yield
    with sa.create_engine(applied_migrations).connect() as conn:
        with conn.begin():
            conn.execute(sa.delete(tables.busy_cache))


@pytest.fixture(autouse=True)
def _clean_appointments(applied_migrations):
    with sa.create_engine(applied_migrations).connect() as conn:
        with conn.begin():
            conn.execute(sa.delete(tables.appointments))
            # The poll service writes no outbox rows (C-4); clean any other test's rows so
            # the "sends no email" assertion is not polluted by cross-test leakage.
            conn.execute(sa.delete(tables.outbox))
    yield


def test_busy_window_is_thirty_days():
    assert busy_time.BUSY_WINDOW == timedelta(days=30)


def test_busy_time_poll_defaults_are_all_zero():
    defaults = busy_time.BusyTimePoll(read_failed=False, checked=0, flagged=0)
    assert defaults == busy_time.BusyTimePoll()


# ----------------------------------------------------------------- flag_affected (pure)


@pytest.mark.req("UC-005.AC5")
def test_flag_affected_flags_overlapped_booked_and_skips_others():
    a = _appointment("APT-0001", FRIDAY_14, event_id="e1")  # 14:00-14:30
    b = _appointment("APT-0002", FRIDAY_14 + timedelta(minutes=30), event_id="e2")  # 14:30-15:00
    cancelled = _appointment(
        "APT-0009",
        FRIDAY_14 + timedelta(minutes=15),
        status=AppointmentStatus.CANCELLED,
    )  # overlaps, but not Booked
    outside = _appointment("APT-0003", FRIDAY_14 + timedelta(hours=3), event_id="e3")  # 17:00

    # The owner blocks 14:00-16:00: not covered by the own merged 14:00-15:00 span.
    blocked = [BusyInterval(FRIDAY_14, FRIDAY_14 + timedelta(hours=2))]

    refs = busy_time.flag_affected([a, b, cancelled, outside], blocked)

    assert refs == ["APT-0001", "APT-0002"]


def test_flag_affected_back_to_back_merged_interval_flags_neither():
    a = _appointment("APT-0001", FRIDAY_14, event_id="e1")  # 14:00-14:30
    b = _appointment("APT-0002", FRIDAY_14 + timedelta(minutes=30), event_id="e2")  # 14:30-15:00

    # freebusy merges the two back-to-back events into one fully-covered span.
    merged = [BusyInterval(FRIDAY_14, FRIDAY_14 + timedelta(hours=1))]

    assert busy_time.flag_affected([a, b], merged) == []


@pytest.mark.req("UC-005.AC5")
def test_flag_affected_block_past_three_back_to_back_flags_all_three():
    a = _appointment("APT-0001", FRIDAY_14, event_id="e1")  # 14:00-14:30
    b = _appointment("APT-0002", FRIDAY_14 + timedelta(minutes=30), event_id="e2")  # 14:30-15:00
    c = _appointment("APT-0003", FRIDAY_14 + timedelta(hours=1), event_id="e3")  # 15:00-15:30

    # A block extending past the merged own span 14:00-15:30 flags every overlapped booking.
    blocked = [BusyInterval(FRIDAY_14, FRIDAY_14 + timedelta(hours=2))]

    assert busy_time.flag_affected([a, b, c], blocked) == ["APT-0001", "APT-0002", "APT-0003"]


@pytest.mark.req("UC-005.AC5")
def test_flag_affected_own_interval_flags_only_null_event_appointment():
    synced = _appointment("APT-0001", FRIDAY_14, event_id="e1")  # own event is 14:00-14:30
    own_interval = [BusyInterval(FRIDAY_14, FRIDAY_14 + timedelta(minutes=30))]

    # Fully covered by its own event span → not flagged.
    assert busy_time.flag_affected([synced], own_interval) == []

    unsynced = _appointment("APT-0002", FRIDAY_14, event_id=None)  # no own event recorded
    # With no own-event span to cover it, the same interval flags the booking.
    assert busy_time.flag_affected([unsynced], own_interval) == ["APT-0002"]


def test_flag_affected_dedupes_references_in_appointment_order():
    a = _appointment("APT-0001", FRIDAY_14, event_id=None)  # 14:00-14:30
    b = _appointment("APT-0002", FRIDAY_14 + timedelta(hours=3), event_id="e2")  # 17:00-17:30

    # Several not-covered intervals all overlap ``a``; the last also covers ``b``.
    busy = [
        BusyInterval(FRIDAY_14, FRIDAY_14 + timedelta(minutes=20)),
        BusyInterval(FRIDAY_14 + timedelta(minutes=15), FRIDAY_14 + timedelta(minutes=35)),
        BusyInterval(FRIDAY_14, FRIDAY_14 + timedelta(hours=4)),
    ]

    assert busy_time.flag_affected([a, b], busy) == ["APT-0001", "APT-0002"]


# ----------------------------------------------------------------- poll (against Postgres)


@pytest.mark.req("UC-005.AC5")
def test_poll_flags_overlapped_appointments_and_sends_no_email(applied_migrations):
    a_start = FRIDAY_14
    b_start = FRIDAY_14 + timedelta(minutes=30)
    _insert(applied_migrations, _appointment("APT-0001", a_start, event_id="e1"))
    _insert(applied_migrations, _appointment("APT-0002", b_start, event_id="e2"))

    reader_calls: dict[str, datetime] = {}

    def reader(time_min: datetime, time_max: datetime) -> list[BusyInterval]:
        reader_calls["time_min"] = time_min
        reader_calls["time_max"] = time_max
        return [BusyInterval(FRIDAY_14, FRIDAY_14 + timedelta(hours=2))]

    result = busy_time.poll(applied_migrations, reader, NOW)

    assert result == busy_time.BusyTimePoll(read_failed=False, checked=2, flagged=2)
    # The reader is asked for the whole 30-day window from ``now``.
    assert reader_calls["time_min"] == NOW
    assert reader_calls["time_max"] == NOW + busy_time.BUSY_WINDOW

    # Both appointments stay Booked and are flagged — never auto-cancelled.
    one = _row(applied_migrations, "APT-0001")
    two = _row(applied_migrations, "APT-0002")
    assert (one["status"], one["flagged"]) == ("Booked", True)
    assert (two["status"], two["flagged"]) == ("Booked", True)

    # C-4: the flag path writes no outbox or email rows, so no cancellation email is sent.
    assert _count(applied_migrations, tables.email_log) == 0
    assert _count(applied_migrations, tables.outbox) == 0

    # The fresh intervals were cached under ``now`` — read back through a separate instance
    # over the same database, so the api process sees what the poll wrote (UC-001.AC4).
    assert BusyTimeCache(applied_migrations).get(NOW) == [
        BusyInterval(FRIDAY_14, FRIDAY_14 + timedelta(hours=2))
    ]


@pytest.mark.req("UC-005.AC5")
@pytest.mark.req("P7")
def test_poll_none_reader_sets_read_failed_and_touches_nothing(applied_migrations):
    _insert(applied_migrations, _appointment("APT-0001", FRIDAY_14, event_id="e1"))
    sentinel = [BusyInterval(FRIDAY_14, FRIDAY_14 + timedelta(hours=1))]
    BusyTimeCache(applied_migrations).put(sentinel, NOW)

    def reader(time_min: datetime, time_max: datetime) -> None:
        return None

    result = busy_time.poll(applied_migrations, reader, NOW)

    assert result == busy_time.BusyTimePoll(read_failed=True, checked=1, flagged=0)
    # R-INT-7: a failed read keeps the existing cache value and its stamp.
    assert BusyTimeCache(applied_migrations).get(NOW) == sentinel
    # No flag is written.
    assert _row(applied_migrations, "APT-0001")["flagged"] is False


@pytest.mark.req("UC-001.AC4")
def test_poll_written_intervals_visible_to_a_separate_cache_instance(applied_migrations):
    # The poll writes through its own instance; a brand-new instance over the same
    # database (the api process) reads the same intervals with no shared memory.
    span = BusyInterval(FRIDAY_14, FRIDAY_14 + timedelta(hours=2))

    def reader(time_min: datetime, time_max: datetime) -> list[BusyInterval]:
        return [span]

    result = busy_time.poll(applied_migrations, reader, NOW)

    assert result == busy_time.BusyTimePoll(read_failed=False, checked=0, flagged=0)
    assert BusyTimeCache(applied_migrations).get(NOW) == [span]
