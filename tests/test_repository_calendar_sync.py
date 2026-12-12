"""Calendar-sync repository additions (S2) — appointment sync status + outbox key guard.

``mark_google_synced`` sets ``google_event_id`` and ``google_sync_status='Synced'`` for the
appointment by ``reference`` (UC-001.AC3); ``mark_google_failed`` sets ``google_sync_status=
'Failed'`` leaving ``google_event_id`` unchanged (still NULL, UC-001.AC8); and
``outbox.has_idempotency_key`` reports whether any outbox row (any status) already carries
that key, which is the exactly-once guard behind the sync alert emails (UC-001.AC8).

All run against the migrated Postgres schema, like the other repository tests.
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
from app.repository import outbox as outbox_repo
from app.repository import tables
from app.repository.appointments import (
    insert_appointment,
    mark_google_failed,
    mark_google_synced,
)

NOW = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)


def _appointment(reference: str, start_time: datetime) -> Appointment:
    """A canonical appointment with deterministic defaults for every stored column."""
    return Appointment(
        reference=reference,
        start_time=start_time,
        end_time=start_time + timedelta(minutes=30),
        status=AppointmentStatus.BOOKED,
        customer_name="A. Customer",
        customer_email="customer@example.com",
        customer_phone=None,
        note=None,
        reminder_choice=ReminderChoice.FIFTEEN_MIN,
        reminder_status=ReminderStatus.PENDING,
        created_at=datetime(2026, 11, 1, tzinfo=UTC),
        google_event_id=None,
        google_sync_status=GoogleSyncStatus.PENDING,
        flagged=False,
    )


def _seed_appointment(url: str, reference: str, start: datetime | None = None) -> None:
    appointment = _appointment(reference, start or datetime(2026, 12, 1, 14, 0, tzinfo=UTC))
    with sa.create_engine(url).connect() as conn:
        with conn.begin():
            insert_appointment(conn, appointment)


def _load_appointment(url: str, reference: str) -> dict:
    with sa.create_engine(url).connect() as conn:
        return dict(
            conn.execute(
                sa.select(tables.appointments).where(tables.appointments.c.reference == reference)
            )
            .mappings()
            .one()
        )


def _seed_outbox(url: str, key: str, *, status: str = "pending") -> None:
    """Insert one committed outbox row and, optionally, move it to a non-pending status."""
    with sa.create_engine(url).connect() as conn:
        with conn.begin():
            row_id = outbox_repo.insert(
                conn,
                channel="email",
                idempotency_key=key,
                payload={"type": "alert"},
                retry=outbox_repo.RetryPolicy(max_attempts=4),
                now=NOW,
            )
    if status == "sent":
        outbox_repo.mark_sent(url, row_id, sent_at=NOW)
    elif status == "failed":
        outbox_repo.mark_failed(url, row_id, last_error="boom")


@pytest.fixture(autouse=True)
def _clean(applied_migrations):
    """Empty the appointments and outbox tables before each test."""
    with sa.create_engine(applied_migrations).connect() as conn:
        with conn.begin():
            conn.execute(sa.delete(tables.appointments))
            conn.execute(sa.delete(tables.outbox))
    yield


# ---------------------------------------------------------------- mark_google_synced


@pytest.mark.req("UC-001.AC3")
def test_mark_google_synced_sets_event_id_and_synced(applied_migrations):
    _seed_appointment(applied_migrations, "APT-0001")

    with sa.create_engine(applied_migrations).connect() as conn:
        with conn.begin():
            mark_google_synced(conn, "APT-0001", "event-123")

    row = _load_appointment(applied_migrations, "APT-0001")
    assert row["google_event_id"] == "event-123"
    assert row["google_sync_status"] == "Synced"


@pytest.mark.req("UC-001.AC3")
def test_mark_google_synced_only_touches_matching_reference(applied_migrations):
    _seed_appointment(applied_migrations, "APT-0001")
    # a different slot: two Booked appointments may not overlap (migration 0005)
    _seed_appointment(applied_migrations, "APT-0002", datetime(2026, 12, 1, 15, 0, tzinfo=UTC))

    with sa.create_engine(applied_migrations).connect() as conn:
        with conn.begin():
            mark_google_synced(conn, "APT-0001", "event-123")

    assert _load_appointment(applied_migrations, "APT-0001")["google_event_id"] == "event-123"
    other = _load_appointment(applied_migrations, "APT-0002")
    assert other["google_event_id"] is None
    assert other["google_sync_status"] == "Pending"


# ---------------------------------------------------------------- mark_google_failed


@pytest.mark.req("UC-001.AC8")
def test_mark_google_failed_sets_failed_and_leaves_event_id_null(applied_migrations):
    _seed_appointment(applied_migrations, "APT-0001")

    with sa.create_engine(applied_migrations).connect() as conn:
        with conn.begin():
            mark_google_failed(conn, "APT-0001")

    row = _load_appointment(applied_migrations, "APT-0001")
    assert row["google_sync_status"] == "Failed"
    assert row["google_event_id"] is None  # never created: left unchanged


# ---------------------------------------------------------------- has_idempotency_key


@pytest.mark.req("UC-001.AC8")
@pytest.mark.parametrize("status", ["pending", "sent", "failed"])
def test_has_idempotency_key_true_for_a_row_of_any_status(applied_migrations, status):
    _seed_outbox(applied_migrations, "alert:google-sync:hour:APT-0001", status=status)

    assert (
        outbox_repo.has_idempotency_key(applied_migrations, "alert:google-sync:hour:APT-0001")
        is True
    )


@pytest.mark.req("UC-001.AC8")
def test_has_idempotency_key_false_for_a_missing_key(applied_migrations):
    _seed_outbox(applied_migrations, "alert:google-sync:hour:APT-0001")

    other_key = "alert:google-sync:hour:APT-0002"
    assert outbox_repo.has_idempotency_key(applied_migrations, other_key) is False
