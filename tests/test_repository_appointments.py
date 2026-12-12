"""Appointment repository (S1) — reference sequence, rows, INV-1 clash, INV-3 count.

Covers ``app.repository.appointments``: ``next_reference`` returns the zero-padded
``APT-NNNN`` reference from ``appointment_reference_seq``; ``insert_appointment`` persists
every stored column and translates the INV-1 duplicate-Booked-start ``IntegrityError`` into
``AppointmentConflict``; ``count_upcoming_booked`` counts only Booked, still-upcoming slots
case-insensitively (INV-3); and ``load_booked_intervals`` returns the Booked start/end pairs
within a window.
"""

import re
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
from app.repository.appointments import (
    AppointmentConflict,
    count_upcoming_booked,
    insert_appointment,
    load_booked_intervals,
    load_synced_booked,
    mark_cancelled,
    next_reference,
)


def _appointment(
    reference: str,
    start_time: datetime,
    *,
    status: AppointmentStatus = AppointmentStatus.BOOKED,
    email: str = "customer@example.com",
    end_time: datetime | None = None,
) -> Appointment:
    """A canonical appointment with deterministic defaults for every stored column."""
    return Appointment(
        reference=reference,
        start_time=start_time,
        end_time=end_time if end_time is not None else start_time + timedelta(minutes=30),
        status=status,
        customer_name="A. Customer",
        customer_email=email,
        customer_phone=None,
        note=None,
        reminder_choice=ReminderChoice.FIFTEEN_MIN,
        reminder_status=ReminderStatus.PENDING,
        created_at=datetime(2026, 11, 1, tzinfo=UTC),
        google_event_id=None,
        google_sync_status=GoogleSyncStatus.PENDING,
        flagged=False,
    )


def _insert(url: str, appointment: Appointment) -> None:
    with sa.create_engine(url).connect() as conn:
        with conn.begin():
            insert_appointment(conn, appointment)


def _insert_row(
    url: str,
    reference: str,
    start_time: datetime,
    *,
    end_time: datetime | None = None,
    status: str = "Booked",
    google_sync_status: str = "Synced",
    google_event_id: str | None = "event-1",
) -> None:
    """Insert one appointment row with every stored column controlled directly."""
    end_time = end_time if end_time is not None else start_time + timedelta(minutes=30)
    with sa.create_engine(url).connect() as conn:
        with conn.begin():
            conn.execute(
                sa.insert(tables.appointments).values(
                    reference=reference,
                    start_time=start_time,
                    end_time=end_time,
                    status=status,
                    customer_name="A. Customer",
                    customer_email="customer@example.com",
                    customer_phone=None,
                    note=None,
                    reminder_choice="15_min",
                    reminder_status="Pending",
                    created_at=datetime(2026, 11, 1, tzinfo=UTC),
                    google_event_id=google_event_id,
                    google_sync_status=google_sync_status,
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


def test_next_reference_is_padded_apt_and_increments(applied_migrations):
    with sa.create_engine(applied_migrations).connect() as conn:
        first = next_reference(conn)
        second = next_reference(conn)

    assert re.fullmatch(r"APT-\d{4}", first)
    assert re.fullmatch(r"APT-\d{4}", second)
    assert second != first


def test_insert_appointment_persists_every_column(applied_migrations):
    start = datetime(2026, 12, 1, 14, 0, tzinfo=UTC)
    _insert(applied_migrations, _appointment("APT-0001", start))

    with sa.create_engine(applied_migrations).connect() as conn:
        row = (
            conn.execute(
                sa.select(tables.appointments).where(tables.appointments.c.reference == "APT-0001")
            )
            .mappings()
            .one()
        )

    assert row["reference"] == "APT-0001"
    assert row["start_time"] == start
    assert row["end_time"] == start + timedelta(minutes=30)
    assert row["status"] == "Booked"
    assert row["customer_name"] == "A. Customer"
    assert row["customer_email"] == "customer@example.com"
    assert row["customer_phone"] is None
    assert row["note"] is None
    assert row["reminder_choice"] == "15_min"
    assert row["reminder_status"] == "Pending"
    assert row["created_at"] == datetime(2026, 11, 1, tzinfo=UTC)
    assert row["google_event_id"] is None
    assert row["google_sync_status"] == "Pending"
    assert row["flagged"] is False


@pytest.mark.req("INV-1")
def test_duplicate_booked_start_raises_conflict(applied_migrations):
    start = datetime(2026, 12, 1, 14, 0, tzinfo=UTC)
    _insert(applied_migrations, _appointment("APT-0001", start))

    with sa.create_engine(applied_migrations).connect() as conn:
        with pytest.raises(AppointmentConflict):
            with conn.begin():
                insert_appointment(conn, _appointment("APT-0002", start))


@pytest.mark.req("INV-3")
def test_count_upcoming_booked_is_booked_only_and_case_insensitive(applied_migrations):
    now = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
    _insert(applied_migrations, _appointment("APT-0001", now + timedelta(days=1)))
    _insert(
        applied_migrations,
        _appointment("APT-0002", now + timedelta(days=2), status=AppointmentStatus.CANCELLED),
    )
    _insert(applied_migrations, _appointment("APT-0003", now - timedelta(days=1)))

    with sa.create_engine(applied_migrations).connect() as conn:
        # The stored email is lower-case; the query is upper-case (case-insensitive INV-3).
        assert count_upcoming_booked(conn, "CUSTOMER@EXAMPLE.COM", now) == 1


def test_load_booked_intervals_returns_booked_pairs_in_window(applied_migrations):
    since = datetime(2026, 12, 1, 0, 0, tzinfo=UTC)
    until = datetime(2026, 12, 3, 0, 0, tzinfo=UTC)
    inside = datetime(2026, 12, 2, 14, 0, tzinfo=UTC)
    _insert(applied_migrations, _appointment("APT-0001", inside))
    _insert(
        applied_migrations,
        _appointment("APT-0002", inside + timedelta(hours=2), status=AppointmentStatus.CANCELLED),
    )
    _insert(applied_migrations, _appointment("APT-0003", datetime(2026, 11, 30, 14, 0, tzinfo=UTC)))

    with sa.create_engine(applied_migrations).connect() as conn:
        intervals = load_booked_intervals(conn, since, until)

    assert intervals == [(inside, inside + timedelta(minutes=30))]


# ---------------------------------------------------------------- S-016: poll reads/writes


def test_load_synced_booked_filters(applied_migrations):
    now = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)

    # Included: Booked + Synced + non-null event id + not ended (two rows, out of order).
    _insert_row(
        applied_migrations,
        "APT-0002",
        now + timedelta(hours=1),
        google_event_id="event-2",
    )
    _insert_row(
        applied_migrations,
        "APT-0001",
        now + timedelta(hours=2),
        google_event_id="event-1",
    )
    # Excluded: already ended (end_time <= now).
    _insert_row(
        applied_migrations,
        "APT-0003",
        now - timedelta(hours=1),
        end_time=now,
        google_event_id="event-3",
    )
    # Excluded: not Synced (still Pending).
    _insert_row(
        applied_migrations,
        "APT-0004",
        now + timedelta(hours=3),
        google_sync_status="Pending",
        google_event_id="event-4",
    )
    # Excluded: Synced but no stored event id.
    _insert_row(
        applied_migrations,
        "APT-0005",
        now + timedelta(hours=4),
        google_event_id=None,
    )
    # Excluded: not Booked (already Cancelled).
    _insert_row(
        applied_migrations,
        "APT-0006",
        now + timedelta(hours=5),
        status="Cancelled",
        google_event_id="event-6",
    )

    with sa.create_engine(applied_migrations).connect() as conn:
        result = load_synced_booked(conn, now)

    assert [a.reference for a in result] == ["APT-0001", "APT-0002"]
    assert all(a.status == AppointmentStatus.BOOKED for a in result)
    assert all(a.google_sync_status == GoogleSyncStatus.SYNCED for a in result)
    assert all(a.google_event_id is not None for a in result)
    assert all(a.end_time > now for a in result)


def test_mark_cancelled_sets_status(applied_migrations):
    start = datetime(2026, 12, 1, 14, 0, tzinfo=UTC)
    _insert_row(applied_migrations, "APT-0001", start, google_event_id="event-1")

    with sa.create_engine(applied_migrations).connect() as conn:
        with conn.begin():
            mark_cancelled(conn, "APT-0001")

    with sa.create_engine(applied_migrations).connect() as conn:
        row = (
            conn.execute(
                sa.select(tables.appointments).where(tables.appointments.c.reference == "APT-0001")
            )
            .mappings()
            .one()
        )

    # Only ``status`` flips: the sync bookkeeping, reminder state and times stay as-is.
    assert row["status"] == "Cancelled"
    assert row["google_sync_status"] == "Synced"
    assert row["google_event_id"] == "event-1"
    assert row["reminder_status"] == "Pending"
    assert row["flagged"] is False
    assert row["start_time"] == start
    assert row["end_time"] == start + timedelta(minutes=30)


@pytest.mark.req("INV-1")
def test_mark_cancelled_frees_slot(applied_migrations):
    start = datetime(2026, 12, 1, 14, 0, tzinfo=UTC)
    _insert_row(applied_migrations, "APT-0001", start, google_event_id="event-1")

    with sa.create_engine(applied_migrations).connect() as conn:
        with conn.begin():
            mark_cancelled(conn, "APT-0001")
            # The INV-1 partial index and the Booked-only exclusion constraint free the
            # slot, so a fresh Booked appointment can take the same start again.
            insert_appointment(conn, _appointment("APT-0002", start))
