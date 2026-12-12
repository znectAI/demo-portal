"""Composition-root wiring for the Google calendar outbox channel (S6).

``create_app`` registers the ``GoogleCalendarEventSender`` (get_access_token = load the
decrypted refresh token then refresh the access token; a not-connected connection raises
``TemporaryFailure``) and the ``CalendarSyncHandler`` under ``google_calendar``. A
not-connected row therefore stays Pending (retryable) while the wired sync handler still
drives the owner's 1-hour alert — proving both registrations without any Google HTTP call.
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
from app.config import Settings
from app.integrations.google_calendar import GOOGLE_CALENDAR_CHANNEL, GoogleCalendarEventSender
from app.jobs import outbox as jobs
from app.main import create_app
from app.observability import new_trace
from app.repository import outbox as repo
from app.repository import tables
from app.repository.appointments import insert_appointment

NOW = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)
REFERENCE = "APT-0001"
OWNER_EMAIL = "owner@example.com"

TRACE_ID = "0af7651916cd43dd8448eb211c80319c"  # pragma: allowlist secret

_SETTINGS = {
    "business_timezone": "Europe/Amsterdam",
    "slot_length_minutes": 30,
    "business_phone": "01234 567890",
    "business_address": "1 Main Street",
    "owner_notification_email": OWNER_EMAIL,
}


def _appointment() -> Appointment:
    return Appointment(
        reference=REFERENCE,
        start_time=datetime(2026, 12, 1, 14, 0, tzinfo=UTC),
        end_time=datetime(2026, 12, 1, 14, 30, tzinfo=UTC),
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


@pytest.fixture(autouse=True)
def _clean(applied_migrations):
    with sa.create_engine(applied_migrations).connect() as conn:
        with conn.begin():
            conn.execute(sa.delete(tables.appointments))
            conn.execute(sa.delete(tables.outbox))
            conn.execute(sa.delete(tables.settings))
            conn.execute(sa.delete(tables.google_connection))
            conn.execute(sa.insert(tables.settings).values(**_SETTINGS))
    yield


def _seed_appointment(url: str) -> None:
    with sa.create_engine(url).connect() as conn:
        with conn.begin():
            insert_appointment(conn, _appointment())


def _insert_google_row(url: str) -> None:
    with sa.create_engine(url).connect() as conn:
        with conn.begin():
            new_trace(TRACE_ID)
            repo.insert(
                conn,
                channel=GOOGLE_CALENDAR_CHANNEL,
                idempotency_key=REFERENCE,
                payload={
                    "calendar_id": "primary",
                    "event": {"summary": "Appointment: A. Customer"},
                },
                retry=repo.RetryPolicy(max_attempts=50),
                now=NOW,
            )


def _channel_rows(url: str, channel: str) -> list[dict]:
    with sa.create_engine(url).connect() as conn:
        return [
            dict(row)
            for row in conn.execute(
                sa.select(tables.outbox).where(tables.outbox.c.channel == channel)
            ).mappings()
        ]


def _load_appointment(url: str) -> dict:
    with sa.create_engine(url).connect() as conn:
        return dict(
            conn.execute(
                sa.select(tables.appointments).where(tables.appointments.c.reference == REFERENCE)
            )
            .mappings()
            .one()
        )


@pytest.mark.req("P3")
def test_create_app_registers_google_event_sender(applied_migrations):
    create_app(Settings(database_url=applied_migrations))

    assert isinstance(jobs._registry[GOOGLE_CALENDAR_CHANNEL], GoogleCalendarEventSender)


@pytest.mark.req("UC-001.AC8")
def test_wired_google_channel_not_connected_stays_pending(applied_migrations):
    """A not-connected Google channel raises TemporaryFailure: the row stays Pending.

    There is no ``google_connection`` row, so the sender's get-access-token callable
    returns ``None`` and raises ``TemporaryFailure``; the booking is unaffected and the row
    is retried rather than failed.
    """
    _seed_appointment(applied_migrations)
    create_app(Settings(database_url=applied_migrations))
    _insert_google_row(applied_migrations)

    jobs.run(applied_migrations, NOW, limit=100)

    rows = _channel_rows(applied_migrations, GOOGLE_CALENDAR_CHANNEL)
    assert rows[0]["status"] == "pending"
    assert rows[0]["attempts"] == 1
    assert _load_appointment(applied_migrations)["google_sync_status"] == "Pending"
    assert _channel_rows(applied_migrations, "email") == []


@pytest.mark.req("UC-001.AC8")
def test_wired_sync_handler_enqueues_hour_alert_after_one_hour(applied_migrations):
    """The wired ``CalendarSyncHandler`` enqueues the owner's 1-hour alert.

    Proves ``create_app`` registered the sync handler (not only the sender): after an hour
    of not-connected retries the hour alert row appears under the ``email`` channel.
    """
    _seed_appointment(applied_migrations)
    create_app(Settings(database_url=applied_migrations))
    _insert_google_row(applied_migrations)

    jobs.run(applied_migrations, NOW, limit=100)  # < 1 h: no alert
    jobs.run(applied_migrations, NOW + timedelta(minutes=61), limit=100)  # >= 1 h: hour alert

    email_rows = _channel_rows(applied_migrations, "email")
    assert [row["idempotency_key"] for row in email_rows] == ["alert:google-sync:hour:APT-0001"]
    assert email_rows[0]["payload"]["recipient"] == OWNER_EMAIL
