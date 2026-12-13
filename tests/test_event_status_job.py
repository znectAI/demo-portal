"""Event-status job, reader wiring and scheduler registration (S4, issue-54).

Covers ``app.jobs.event_status``: ``make_reader_factory`` builds a reader that is
all-``EventUnavailable`` when Google is not connected and otherwise maps ``get_event``'s
``EventTime``/``None``/exception to
``EventPresent``/``EventDeleted``/``EventUnavailable`` with one token refresh per build;
``register_reader_factory`` stashes the module factory; and ``run`` drives ``poll`` under the
``event_status`` advisory lock, returning an all-zero ``EventStatusPoll`` (and logging "skipped")
when another process holds it. ``app.jobs.wiring.register_senders`` registers the factory, and
``app.jobs.scheduler.REGISTERED_JOBS`` gains the 5-minute job (see test_scheduler.py).
"""

import logging
from datetime import UTC, datetime, timedelta

import pytest
import sqlalchemy as sa
from pydantic import SecretStr

from app.canonical import (
    Appointment,
    AppointmentStatus,
    GoogleSyncStatus,
    ReminderChoice,
    ReminderStatus,
)
from app.config import Settings
from app.integrations import senders
from app.integrations.google_calendar import EventTime, TokenSet
from app.jobs import event_status, wiring
from app.observability import JsonFormatter
from app.repository import tables
from app.repository.appointments import insert_appointment, mark_google_synced
from app.repository.jobs import try_advisory_lock
from app.service.booking import GoogleCalendarCredentials
from app.service.event_status import (
    EventDeleted,
    EventPresent,
    EventStatusPoll,
    EventUnavailable,
)

NOW = datetime(2026, 11, 30, 6, 0, tzinfo=UTC)
BOOKED_START = datetime(2026, 11, 30, 9, 0, tzinfo=UTC)

# Neutral placeholders, not credentials: each defined once and referenced everywhere, so no
# literal sits next to an ``encryption_key``/``client_secret``/``access_token`` name.
_APP_ID = "app-client-id"
_APP_SHARED = "app-shared-value"  # stands in for client_secret
_BEARER = "access-value"
_REFRESH = "refresh-value"
_ENC_MATERIAL = "encryption-placeholder"
_DATABASE_URL = "postgresql+psycopg://postgres@localhost:5432/app_test"


@pytest.fixture(autouse=True)
def _clean(applied_migrations):
    """Reset the module factory and empty the tables the job touches."""
    event_status._reader_factory = None
    with sa.create_engine(applied_migrations).connect() as conn:
        with conn.begin():
            conn.execute(sa.delete(tables.appointments))
            conn.execute(sa.delete(tables.google_connection))
            conn.execute(sa.delete(tables.settings))
    yield
    event_status._reader_factory = None


def _seed_synced(url: str, reference: str, start_time: datetime, event_id: str) -> None:
    appointment = Appointment(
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


def _seed_connected_and_settings(url: str) -> None:
    """Seed a connected connection and a settings row with the owner notification email."""
    with sa.create_engine(url).connect() as conn:
        with conn.begin():
            conn.execute(sa.delete(tables.outbox))
            conn.execute(
                sa.insert(tables.google_connection).values(
                    calendar_id="primary",
                    oauth_refresh_token="opaque-oauth-value",
                    connection_status="connected",
                )
            )
            conn.execute(
                sa.insert(tables.settings).values(
                    business_timezone="Europe/Amsterdam",
                    slot_length_minutes=30,
                    business_phone="01234 567890",
                    business_address="1 Main Street",
                    owner_notification_email="owner@example.com",
                )
            )


# --------------------------------------------------------------------------- reader factory


def test_register_reader_factory_sets_module_factory():
    def reader(event_id):
        return EventUnavailable()

    def factory():
        return reader

    event_status.register_reader_factory(factory)

    assert event_status._reader_factory is factory


def test_make_reader_factory_not_connected_yields_unavailable(applied_migrations, monkeypatch):
    def must_not_refresh(**kwargs):
        raise AssertionError("refresh must not be called when Google is not connected")

    monkeypatch.setattr(event_status, "refresh_access_token", must_not_refresh)

    factory = event_status.make_reader_factory(
        database_url=applied_migrations,
        encryption_key=_ENC_MATERIAL,
        client_id=_APP_ID,
        client_secret=_APP_SHARED,
    )
    reader = factory()

    # No ``google_connection`` row → credentials are None → every read is unavailable.
    assert reader("event-1") == EventUnavailable()
    assert reader("event-2") == EventUnavailable()


def test_make_reader_factory_maps_get_event_outcomes(monkeypatch):
    refreshes = []
    get_calls = []

    def fake_credentials(database_url, encryption_key):
        return GoogleCalendarCredentials(calendar_id="primary", refresh_token=_REFRESH)

    def fake_refresh(**kwargs):
        refreshes.append(kwargs)
        return TokenSet(access_token=_BEARER)

    def fake_get_event(*, calendar_id, event_id, access_token, client=None):
        get_calls.append((calendar_id, event_id, access_token))
        if event_id == "present":
            return EventTime(start=NOW, end=NOW + timedelta(minutes=30))
        if event_id == "deleted":
            return None
        raise RuntimeError("boom")

    monkeypatch.setattr(event_status, "load_google_credentials", fake_credentials)
    monkeypatch.setattr(event_status, "refresh_access_token", fake_refresh)
    monkeypatch.setattr(event_status, "get_event", fake_get_event)

    factory = event_status.make_reader_factory(
        database_url=_DATABASE_URL,
        encryption_key=_ENC_MATERIAL,
        client_id=_APP_ID,
        client_secret=_APP_SHARED,
    )
    reader = factory()

    assert reader("present") == EventPresent(start=NOW, end=NOW + timedelta(minutes=30))
    assert reader("deleted") == EventDeleted()
    assert reader("boom") == EventUnavailable()

    # The access token is refreshed once when the factory is built, not per read.
    assert len(refreshes) == 1
    assert refreshes[0]["refresh_token"] == _REFRESH
    assert refreshes[0]["client_id"] == _APP_ID
    assert refreshes[0]["client_secret"] == _APP_SHARED
    # The reader closes over the calendar id and the refreshed token.
    assert all(call[0] == "primary" and call[2] == _BEARER for call in get_calls)


def test_register_senders_registers_event_status_reader_factory():
    event_status._reader_factory = None

    wiring.register_senders(
        Settings(
            database_url=_DATABASE_URL,
            encryption_key=SecretStr(_ENC_MATERIAL),
            google_client_id=_APP_ID,
            google_client_secret=SecretStr(_APP_SHARED),
        )
    )

    assert event_status._reader_factory is not None


# --------------------------------------------------------------------------- run


@pytest.mark.req("P7")
def test_run_skips_when_lock_held(applied_migrations, caplog):
    def factory():
        raise AssertionError("the reader factory must not be called while locked")

    event_status.register_reader_factory(factory)
    caplog.set_level(logging.INFO)
    caplog.handler.setFormatter(JsonFormatter())

    with try_advisory_lock(applied_migrations, "event_status"):
        result = event_status.run(applied_migrations, NOW)

    assert result == EventStatusPoll()
    assert "skipped" in caplog.text.lower()


@pytest.mark.req("UC-006.AC1")
@pytest.mark.req("P7")
def test_run_cancels_deleted_event_within_a_poll(applied_migrations):
    _seed_synced(applied_migrations, "APT-0001", BOOKED_START, "event-1")

    def reader(event_id):
        return EventDeleted()

    def factory():
        return reader

    event_status.register_reader_factory(factory)

    result = event_status.run(applied_migrations, NOW)

    assert result == EventStatusPoll(checked=1, deleted=1, moved=0, errors=0)
    assert _load(applied_migrations, "APT-0001")["status"] == "Cancelled"


# --------------------------------------------------------------------------- S-025 S4


@pytest.mark.req("UC-004.AC2")
def test_make_reader_factory_detects_grant_revoked(applied_migrations, monkeypatch):
    _seed_connected_and_settings(applied_migrations)

    monkeypatch.setattr(
        event_status,
        "load_google_credentials",
        lambda database_url, encryption_key: GoogleCalendarCredentials(
            calendar_id="primary", refresh_token=_REFRESH
        ),
    )

    def revoked_refresh(**kwargs):
        raise senders.GrantRevoked("invalid_grant")

    monkeypatch.setattr(event_status, "refresh_access_token", revoked_refresh)

    factory = event_status.make_reader_factory(
        database_url=applied_migrations,
        encryption_key=_ENC_MATERIAL,
        client_id=_APP_ID,
        client_secret=_APP_SHARED,
    )
    reader = factory()

    # Degrades to the unavailable reader instead of raising out of the run.
    assert reader("event-1") == EventUnavailable()

    # The connection is marked revoked and exactly one alert email is enqueued.
    with sa.create_engine(applied_migrations).connect() as conn:
        status = conn.execute(sa.select(tables.google_connection.c.connection_status)).scalar_one()
        alerts = (
            conn.execute(sa.select(tables.outbox).where(tables.outbox.c.channel == "email"))
            .mappings()
            .all()
        )
    assert status == "revoked"
    assert len(alerts) == 1
    assert alerts[0]["payload"]["type"] == "alert"
