"""Event-status poll service (S3, issue-54): ``poll`` applies each ``EventRead`` result.

``poll(database_url, reader, now)`` loads the Synced Booked not-ended appointments and, per
row in its own transaction, turns a ``EventDeleted`` into ``status=Cancelled`` (freeing the
slot via the INV-1 partial index), a ``EventPresent`` whose start/end differ into a
Cancellation plus a busy-cache write, an equal ``EventPresent`` into a no-op, and a
``EventUnavailable`` into an ``errors += 1`` (appointment untouched) — without one bad item
stopping the rest. The service lives in ``app.service.event_status`` (S3); the 5-minute job
that drives it is tested separately in ``test_event_status_job.py`` (S4).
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
from app.repository.appointments import insert_appointment, mark_google_synced
from app.service import slot_list
from app.service.busy_cache import BusyInterval, BusyTimeCache
from app.service.event_status import (
    EventDeleted,
    EventPresent,
    EventStatusPoll,
    EventUnavailable,
    poll,
)

# Monday 2026-11-30. Amsterdam is CET (UTC+1) in November.
NOW = datetime(2026, 11, 30, 6, 0, tzinfo=UTC)  # the poll's UTC-aware "now"
NOW_LOCAL_08 = datetime(2026, 11, 30, 8, 0)  # the naive local "now" list_slots expects
BOOKED_START = datetime(2026, 11, 30, 9, 0, tzinfo=UTC)  # Monday 10:00 local (09:00Z)
BOOKED_END = BOOKED_START + timedelta(minutes=30)

_SETTINGS = {
    "business_timezone": "Europe/Amsterdam",
    "slot_length_minutes": 30,
    "business_phone": "01234 567890",
    "business_address": "1 Main Street, Amsterdam",
    "owner_notification_email": "owner@example.com",
}


@pytest.fixture(autouse=True)
def _clean(applied_migrations):
    """Empty the appointment table, seed the slot-list settings and clear the busy cache."""
    with sa.create_engine(applied_migrations).connect() as conn:
        with conn.begin():
            conn.execute(sa.delete(tables.busy_cache))
            conn.execute(sa.delete(tables.appointments))
            conn.execute(sa.delete(tables.settings))
            conn.execute(sa.insert(tables.settings).values(**_SETTINGS))
    yield
    with sa.create_engine(applied_migrations).connect() as conn:
        with conn.begin():
            conn.execute(sa.delete(tables.busy_cache))


def _seed_synced(
    url: str,
    reference: str,
    start_time: datetime,
    event_id: str,
    *,
    end_time: datetime | None = None,
) -> None:
    """Insert a Synced Booked appointment carrying ``event_id``."""
    end_time = end_time if end_time is not None else start_time + timedelta(minutes=30)
    appointment = Appointment(
        reference=reference,
        start_time=start_time,
        end_time=end_time,
        status=AppointmentStatus.BOOKED,
        customer_name="A. Customer",
        customer_email="customer@example.com",
        customer_phone=None,
        note=None,
        reminder_choice=ReminderChoice.FIFTEEN_MIN,
        reminder_status=ReminderStatus.PENDING,
        created_at=NOW,
        google_event_id=None,
        google_sync_status=GoogleSyncStatus.PENDING,
        flagged=False,
    )
    with sa.create_engine(url).connect() as conn:
        with conn.begin():
            insert_appointment(conn, appointment)
            mark_google_synced(conn, reference, event_id)


def _load(url: str, reference: str) -> dict:
    with sa.create_engine(url).connect() as conn:
        return dict(
            conn.execute(
                sa.select(tables.appointments).where(tables.appointments.c.reference == reference)
            )
            .mappings()
            .one()
        )


def _slot_starts(url: str) -> set[datetime]:
    return {s.start_time for s in slot_list.list_slots(url, NOW_LOCAL_08)}


# --------------------------------------------------------------------------- dataclasses


def test_event_read_dataclass_shapes():
    assert {f.name for f in EventDeleted.__dataclass_fields__.values()} == set()
    assert {f.name for f in EventPresent.__dataclass_fields__.values()} == {"start", "end"}
    assert {f.name for f in EventUnavailable.__dataclass_fields__.values()} == set()


def test_event_status_poll_result_fields_and_defaults():
    assert {f.name for f in EventStatusPoll.__dataclass_fields__.values()} == {
        "checked",
        "deleted",
        "moved",
        "errors",
    }
    assert EventStatusPoll() == EventStatusPoll(checked=0, deleted=0, moved=0, errors=0)


# --------------------------------------------------------------------------- UC-006.AC1


@pytest.mark.req("UC-006.AC1")
def test_deleted_event_cancels_and_frees_slot(applied_migrations):
    _seed_synced(applied_migrations, "APT-0001", BOOKED_START, "event-1")
    assert BOOKED_START not in _slot_starts(applied_migrations)

    result = poll(applied_migrations, lambda event_id: EventDeleted(), NOW)

    assert result == EventStatusPoll(checked=1, deleted=1, moved=0, errors=0)
    assert _load(applied_migrations, "APT-0001")["status"] == "Cancelled"
    # The freed slot is offered again by list_slots.
    assert BOOKED_START in _slot_starts(applied_migrations)


@pytest.mark.req("UC-006.AC1")
def test_moved_event_cancels_and_busies_new_time(applied_migrations):
    _seed_synced(applied_migrations, "APT-0001", BOOKED_START, "event-1")
    new_start = BOOKED_START + timedelta(hours=1)
    new_end = new_start + timedelta(minutes=30)

    result = poll(
        applied_migrations,
        lambda event_id: EventPresent(start=new_start, end=new_end),
        NOW,
    )

    assert result == EventStatusPoll(checked=1, deleted=0, moved=1, errors=0)
    assert _load(applied_migrations, "APT-0001")["status"] == "Cancelled"
    assert BusyTimeCache(applied_migrations).get(NOW) == [
        BusyInterval(start=new_start, end=new_end)
    ]


@pytest.mark.req("UC-006.AC1")
def test_ended_appointment_is_not_polled(applied_migrations):
    # end_time <= now: a past appointment is never re-read. The range must stay valid
    # (start < end) or the INV-1 exclusion constraint's tstzrange rejects the seed row.
    _seed_synced(
        applied_migrations,
        "APT-0001",
        NOW - timedelta(hours=1),
        "event-1",
        end_time=NOW,
    )
    calls = []

    def reader(event_id):
        calls.append(event_id)
        return EventDeleted()

    result = poll(applied_migrations, reader, NOW)

    assert result == EventStatusPoll(checked=0, deleted=0, moved=0, errors=0)
    assert calls == []


# --------------------------------------------------------------------------- unchanged / errors


@pytest.mark.req("UC-006.AC1")
def test_unchanged_event_stays_booked(applied_migrations):
    _seed_synced(applied_migrations, "APT-0001", BOOKED_START, "event-1")

    result = poll(
        applied_migrations,
        lambda event_id: EventPresent(start=BOOKED_START, end=BOOKED_END),
        NOW,
    )

    assert result == EventStatusPoll(checked=1, deleted=0, moved=0, errors=0)
    assert _load(applied_migrations, "APT-0001")["status"] == "Booked"
    # No cache write for an unchanged event.
    assert BusyTimeCache(applied_migrations).get(NOW) is None


@pytest.mark.req("P7")
def test_unavailable_item_is_skipped_and_counted_error(applied_migrations):
    _seed_synced(applied_migrations, "APT-0001", BOOKED_START, "event-1")

    result = poll(applied_migrations, lambda event_id: EventUnavailable(), NOW)

    assert result == EventStatusPoll(checked=1, deleted=0, moved=0, errors=1)
    assert _load(applied_migrations, "APT-0001")["status"] == "Booked"
    assert BusyTimeCache(applied_migrations).get(NOW) is None


@pytest.mark.req("P7")
def test_unavailable_item_does_not_stop_the_rest(applied_migrations):
    _seed_synced(applied_migrations, "APT-0001", BOOKED_START, "event-1")
    _seed_synced(applied_migrations, "APT-0002", BOOKED_START + timedelta(hours=2), "event-2")
    outcomes = {"event-1": EventUnavailable(), "event-2": EventDeleted()}

    result = poll(applied_migrations, lambda event_id: outcomes[event_id], NOW)

    assert result == EventStatusPoll(checked=2, deleted=1, moved=0, errors=1)
    # The unavailable item is untouched; the deleted one still cancels.
    assert _load(applied_migrations, "APT-0001")["status"] == "Booked"
    assert _load(applied_migrations, "APT-0002")["status"] == "Cancelled"


@pytest.mark.req("UC-001.AC4")
def test_moved_event_append_visible_to_separate_instance_and_drops_slot(applied_migrations):
    _seed_synced(applied_migrations, "APT-0001", BOOKED_START, "event-1")
    new_start = BOOKED_START + timedelta(hours=1)
    new_end = new_start + timedelta(minutes=30)

    # The moved-to slot is currently offered.
    assert new_start in _slot_starts(applied_migrations)

    result = poll(
        applied_migrations,
        lambda event_id: EventPresent(start=new_start, end=new_end),
        NOW,
    )

    assert result == EventStatusPoll(checked=1, deleted=0, moved=1, errors=0)
    # The append lands in the shared database cache, readable by a separate instance...
    assert BusyTimeCache(applied_migrations).get(NOW) == [
        BusyInterval(start=new_start, end=new_end)
    ]
    # ...and the slot list given that cache drops the moved-to slot (UC-001.AC4).
    busy = BusyTimeCache(applied_migrations).get(NOW) or []
    starts = {s.start_time for s in slot_list.list_slots(applied_migrations, NOW_LOCAL_08, busy)}
    assert new_start not in starts
