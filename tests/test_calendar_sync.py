"""Calendar sync handler + the story's acceptance criteria (S5).

The ``CalendarSyncHandler`` turns outbox dispatcher events back into appointment state:
``on_sent`` stores the created Google event id and sets ``google_sync_status=Synced``
(UC-001.AC3); ``on_retry`` leaves the appointment ``Pending`` and, once the row has been
failing for an hour, enqueues the owner's "hour" alert exactly once; ``on_failed`` sets
``Failed`` and enqueues the "final" alert (UC-001.AC8). Exactly one event is created across
retries because every attempt carries the appointment reference as its idempotency key.

The dispatcher (S4) is driven through ``jobs.run`` with a scripted Google sender and a
registered ``CalendarSyncHandler``, against the migrated Postgres schema.
"""

from datetime import UTC, datetime, timedelta

import pytest
import sqlalchemy as sa

from app.canonical import (
    Appointment,
    AppointmentStatus,
    GoogleConnectionStatus,
    GoogleSyncStatus,
    ReminderChoice,
    ReminderStatus,
)
from app.integrations import senders
from app.integrations.google_calendar import GOOGLE_CALENDAR_CHANNEL
from app.jobs import outbox as jobs
from app.mapping.google_calendar import to_google_event
from app.observability import new_trace
from app.repository import google_connection as google_connection_repo
from app.repository import outbox as repo
from app.repository import tables
from app.repository.appointments import insert_appointment
from app.service.calendar_sync import CalendarSyncHandler

NOW = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)
REFERENCE = "APT-0001"
OWNER_EMAIL = "owner@example.com"

TRACE_ID = "0af7651916cd43dd8448eb211c80319c"  # pragma: allowlist secret

# The single settings row every test seeds; ``owner_notification_email`` is what
# ``_enqueue_alert`` addresses the alerts to.
_SETTINGS = {
    "business_timezone": "Europe/Amsterdam",
    "slot_length_minutes": 30,
    "business_phone": "01234 567890",
    "business_address": "1 Main Street",
    "owner_notification_email": OWNER_EMAIL,
}


def _appointment(**overrides) -> Appointment:
    """A canonical appointment whose reference doubles as the outbox idempotency key."""
    values = dict(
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
    values.update(overrides)
    return Appointment(**values)


class _ScriptedSender:
    """Raises/returns per a script of outcomes (an exception class = raise, else return)."""

    def __init__(self, outcomes: list) -> None:
        self._outcomes = list(outcomes)
        self.calls: list[dict] = []

    def send(self, *, payload, idempotency_key, trace_id):
        self.calls.append(
            {"payload": payload, "idempotency_key": idempotency_key, "trace_id": trace_id}
        )
        outcome = self._outcomes.pop(0)
        if isinstance(outcome, type) and issubclass(outcome, BaseException):
            raise outcome("scripted google failure")
        return outcome


@pytest.fixture(autouse=True)
def _clean(applied_migrations):
    """Empty the affected tables and reseed the single settings row before each test."""
    with sa.create_engine(applied_migrations).connect() as conn:
        with conn.begin():
            conn.execute(sa.delete(tables.appointments))
            conn.execute(sa.delete(tables.outbox))
            conn.execute(sa.delete(tables.settings))
            conn.execute(sa.insert(tables.settings).values(**_SETTINGS))
    yield


def _seed_appointment(url: str) -> None:
    with sa.create_engine(url).connect() as conn:
        with conn.begin():
            insert_appointment(conn, _appointment())


def _register(url: str, outcomes: list) -> _ScriptedSender:
    """Register a scripted Google sender and a real ``CalendarSyncHandler``."""
    sender = _ScriptedSender(outcomes)
    jobs.register_sender(GOOGLE_CALENDAR_CHANNEL, sender)
    jobs.register_sync(GOOGLE_CALENDAR_CHANNEL, CalendarSyncHandler(database_url=url))
    return sender


def _insert_google_row(url: str, retry: repo.RetryPolicy | None = None) -> int:
    retry = retry if retry is not None else repo.RetryPolicy(max_attempts=50)
    with sa.create_engine(url).connect() as conn:
        with conn.begin():
            return repo.insert(
                conn,
                channel=GOOGLE_CALENDAR_CHANNEL,
                idempotency_key=REFERENCE,
                payload={"calendar_id": "primary", "event": to_google_event(_appointment())},
                retry=retry,
                now=NOW,
            )


def _load_appointment(url: str) -> dict:
    with sa.create_engine(url).connect() as conn:
        return dict(
            conn.execute(
                sa.select(tables.appointments).where(tables.appointments.c.reference == REFERENCE)
            )
            .mappings()
            .one()
        )


def _channel_rows(url: str, channel: str) -> list[dict]:
    with sa.create_engine(url).connect() as conn:
        return [
            dict(row)
            for row in conn.execute(
                sa.select(tables.outbox).where(tables.outbox.c.channel == channel)
            ).mappings()
        ]


# --------------------------------------------------------------------------- UC-001.AC3


@pytest.mark.req("UC-001.AC3")
def test_success_sets_synced_and_event_id(applied_migrations):
    _seed_appointment(applied_migrations)
    sender = _register(applied_migrations, ["event-1"])
    _insert_google_row(applied_migrations)

    jobs.run(applied_migrations, NOW, limit=100)

    stored = _load_appointment(applied_migrations)
    assert stored["google_event_id"] == "event-1"
    assert stored["google_sync_status"] == "Synced"

    google_rows = _channel_rows(applied_migrations, GOOGLE_CALENDAR_CHANNEL)
    assert [row["status"] for row in google_rows] == ["sent"]

    # The event body still matches EX-GCAL-1 / to_google_event (S-006): titled
    # "Appointment: <customer name>", carrying the reference in the portalRef idempotency
    # key and the reference/email/reminder in the description.
    event = sender.calls[0]["payload"]["event"]
    assert event == to_google_event(_appointment())
    assert event["summary"] == "Appointment: A. Customer"
    assert event["extendedProperties"]["private"]["portalRef"] == REFERENCE
    assert "Reference: APT-0001" in event["description"]
    assert "Email: customer@example.com" in event["description"]
    assert "Reminder: 15 minutes before" in event["description"]


# --------------------------------------------------------------------------- UC-001.AC8


@pytest.mark.req("UC-001.AC8")
def test_pending_through_retries(applied_migrations):
    _seed_appointment(applied_migrations)
    _register(applied_migrations, [senders.TemporaryFailure] * 3)
    _insert_google_row(applied_migrations)

    jobs.run(applied_migrations, NOW, limit=100)
    jobs.run(applied_migrations, NOW + timedelta(seconds=60), limit=100)
    jobs.run(applied_migrations, NOW + timedelta(seconds=180), limit=100)

    stored = _load_appointment(applied_migrations)
    assert stored["google_sync_status"] == "Pending"
    assert stored["google_event_id"] is None

    rows = _channel_rows(applied_migrations, GOOGLE_CALENDAR_CHANNEL)
    assert rows[0]["status"] == "pending"
    assert rows[0]["attempts"] == 3


@pytest.mark.req("UC-001.AC8")
def test_backoff_caps_at_thirty_minutes(applied_migrations):
    _seed_appointment(applied_migrations)
    _register(applied_migrations, [senders.TemporaryFailure] * 7)
    _insert_google_row(applied_migrations)

    current = NOW
    for expected_delay in (60, 120, 240, 480, 960, 1800, 1800):
        jobs.run(applied_migrations, current, limit=100)
        row = _channel_rows(applied_migrations, GOOGLE_CALENDAR_CHANNEL)[0]
        assert row["status"] == "pending"
        assert row["next_attempt_at"] == current + timedelta(seconds=expected_delay)
        current = row["next_attempt_at"]


@pytest.mark.req("UC-001.AC8")
def test_alert_after_one_hour_once(applied_migrations):
    _seed_appointment(applied_migrations)
    _register(applied_migrations, [senders.TemporaryFailure] * 3)
    _insert_google_row(applied_migrations)

    # Before the 1-hour mark no alert exists.
    jobs.run(applied_migrations, NOW, limit=100)
    assert _channel_rows(applied_migrations, "email") == []

    # The first retry at/after 1 hour enqueues exactly one "hour" alert addressed to the
    # owner, naming stage + reference in its idempotency key.
    jobs.run(applied_migrations, NOW + timedelta(minutes=61), limit=100)
    email_rows = _channel_rows(applied_migrations, "email")
    assert [row["idempotency_key"] for row in email_rows] == ["alert:google-sync:hour:APT-0001"]
    assert email_rows[0]["payload"]["recipient"] == OWNER_EMAIL
    assert email_rows[0]["payload"]["type"] == "alert"

    # A further retry past the hour never enqueues a second hour alert.
    jobs.run(applied_migrations, NOW + timedelta(minutes=63), limit=100)
    email_rows = _channel_rows(applied_migrations, "email")
    assert [row["idempotency_key"] for row in email_rows] == ["alert:google-sync:hour:APT-0001"]


@pytest.mark.req("UC-001.AC8")
def test_final_failure_sets_failed_and_second_alert(applied_migrations):
    _seed_appointment(applied_migrations)
    _register(applied_migrations, [senders.TemporaryFailure, senders.TemporaryFailure])
    retry = repo.RetryPolicy(max_attempts=2, base_delay_seconds=60, cap_delay_seconds=1800)
    _insert_google_row(applied_migrations, retry=retry)

    jobs.run(applied_migrations, NOW, limit=100)  # attempt 1 -> retry
    jobs.run(applied_migrations, NOW + timedelta(seconds=60), limit=100)  # attempt 2 -> failed

    stored = _load_appointment(applied_migrations)
    assert stored["google_sync_status"] == "Failed"
    assert stored["google_event_id"] is None  # never created: left NULL

    assert _channel_rows(applied_migrations, GOOGLE_CALENDAR_CHANNEL)[0]["status"] == "failed"

    email_rows = _channel_rows(applied_migrations, "email")
    assert [row["idempotency_key"] for row in email_rows] == ["alert:google-sync:final:APT-0001"]
    assert email_rows[0]["payload"]["recipient"] == OWNER_EMAIL


@pytest.mark.req("UC-001.AC8")
def test_recovery_creates_no_duplicate(applied_migrations):
    _seed_appointment(applied_migrations)
    sender = _register(applied_migrations, [senders.TemporaryFailure, "event-1"])
    _insert_google_row(applied_migrations)

    jobs.run(applied_migrations, NOW, limit=100)  # fails (temporary)
    jobs.run(applied_migrations, NOW + timedelta(seconds=60), limit=100)  # recovers

    # Both attempts carry the same idempotency key (the reference), so the list-then-create
    # sender never makes a second event (R-AC-8).
    assert [call["idempotency_key"] for call in sender.calls] == [REFERENCE, REFERENCE]

    stored = _load_appointment(applied_migrations)
    assert stored["google_event_id"] == "event-1"
    assert stored["google_sync_status"] == "Synced"

    google_rows = _channel_rows(applied_migrations, GOOGLE_CALENDAR_CHANNEL)
    assert len(google_rows) == 1
    assert google_rows[0]["status"] == "sent"


# --------------------------------------------------------------------------- S-025 S3: on_revoked


def _seed_connected_google(url: str) -> None:
    with sa.create_engine(url).connect() as conn:
        with conn.begin():
            conn.execute(sa.delete(tables.google_connection))
            google_connection_repo.upsert_google_connection(
                conn,
                calendar_id="primary",
                oauth_refresh_token="opaque-oauth-value",
                connection_status=GoogleConnectionStatus.CONNECTED,
            )


def _google_connection_status(url: str) -> str:
    with sa.create_engine(url).connect() as conn:
        return conn.execute(
            sa.select(tables.google_connection.c.connection_status)
        ).scalar_one()


@pytest.mark.req("UC-004.AC2")
def test_grant_revoked_marks_connection_and_enqueues_one_alert(applied_migrations):
    _seed_appointment(applied_migrations)
    _seed_connected_google(applied_migrations)
    _register(applied_migrations, [senders.GrantRevoked])
    new_trace(TRACE_ID)
    _insert_google_row(applied_migrations)

    jobs.run(applied_migrations, NOW, limit=100)

    assert _google_connection_status(applied_migrations) == "revoked"

    email_rows = _channel_rows(applied_migrations, "email")
    assert [row["idempotency_key"] for row in email_rows] == [
        f"alert:google-connection:{TRACE_ID}"
    ]
    assert email_rows[0]["payload"]["recipient"] == OWNER_EMAIL
    assert email_rows[0]["payload"]["type"] == "alert"
    assert email_rows[0]["payload"]["email"]["subject"] == "Reconnect your Google Calendar"

    # The detecting row retries normally: still pending, attempts advanced, never failed.
    google_rows = _channel_rows(applied_migrations, GOOGLE_CALENDAR_CHANNEL)
    assert google_rows[0]["status"] == "pending"
    assert google_rows[0]["attempts"] == 1

    # Only the connection is marked; the appointment stays Pending through the retry.
    stored = _load_appointment(applied_migrations)
    assert stored["google_sync_status"] == "Pending"
    assert stored["google_event_id"] is None
