"""Busy-time job, reader wiring and scheduler registration (S2, UC-005.AC5, P7).

Covers ``app.jobs.busy_time``: ``make_busy_reader_factory`` builds a reader that is
always-``None`` (unavailable) when Google is not connected, otherwise refreshes the access
token once and maps the integration ``freebusy`` intervals onto cache ``BusyInterval``s,
returning ``None`` on any read failure; ``register_busy_reader_factory`` stashes the module
factory; and ``run`` drives ``poll`` under the ``busy_time`` advisory lock, logging "skipped"
and returning an all-zero ``BusyTimePoll`` when another process holds it.
``app.jobs.wiring.register_senders`` registers the factory, and the scheduler gains the
5-minute job (see test_scheduler.py).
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
from app.integrations.google_calendar import BusyInterval as IntegrationBusyInterval
from app.integrations.google_calendar import TokenSet
from app.jobs import busy_time, wiring
from app.observability import JsonFormatter
from app.repository import tables
from app.repository.appointments import insert_appointment, mark_google_synced
from app.repository.jobs import try_advisory_lock
from app.service.booking import GoogleCalendarCredentials
from app.service.busy_cache import BusyInterval

NOW = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)
FRIDAY_14 = datetime(2026, 12, 4, 14, 0, tzinfo=UTC)

# Neutral placeholders, not credentials: each defined once and referenced everywhere, so no
# literal sits next to an ``encryption_key``/``client_secret``/``refresh_token``/``access_token``
# name.
_APP_ID = "app-client-id"
_APP_SHARED = "app-shared-value"  # stands in for client_secret
_BEARER = "access-value"
_REFRESH = "refresh-value"
_ENC_MATERIAL = "encryption-placeholder"
_DATABASE_URL = "postgresql+psycopg://postgres@localhost:5432/app_test"


@pytest.fixture(autouse=True)
def _clean(applied_migrations):
    """Reset the module factory, busy cache table and the tables the job touches."""
    busy_time._reader_factory = None
    with sa.create_engine(applied_migrations).connect() as conn:
        with conn.begin():
            conn.execute(sa.delete(tables.busy_cache))
            conn.execute(sa.delete(tables.appointments))
            conn.execute(sa.delete(tables.google_connection))
            conn.execute(sa.delete(tables.settings))
    yield
    busy_time._reader_factory = None


def _seed_booked(url: str, reference: str, start_time: datetime, event_id: str) -> None:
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


def _flagged(url: str, reference: str) -> bool:
    with sa.create_engine(url).connect() as conn:
        return conn.execute(
            sa.select(tables.appointments.c.flagged).where(
                tables.appointments.c.reference == reference
            )
        ).scalar_one()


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


def test_register_busy_reader_factory_sets_module_factory():
    def reader(time_min, time_max):
        return None

    def factory():
        return reader

    busy_time.register_busy_reader_factory(factory)

    assert busy_time._reader_factory is factory


def test_make_busy_reader_factory_not_connected_yields_none(applied_migrations, monkeypatch):
    def must_not_refresh(**kwargs):
        raise AssertionError("refresh must not be called when Google is not connected")

    monkeypatch.setattr(busy_time, "refresh_access_token", must_not_refresh)

    factory = busy_time.make_busy_reader_factory(
        database_url=applied_migrations,
        encryption_key=_ENC_MATERIAL,
        client_id=_APP_ID,
        client_secret=_APP_SHARED,
    )
    reader = factory()

    # No ``google_connection`` row → credentials are None → the reader is always-None
    # without any network call.
    assert reader(NOW, NOW + timedelta(days=30)) is None


def test_make_busy_reader_factory_maps_freebusy_and_refreshes_once(monkeypatch):
    refreshes = []
    freebusy_calls = []

    def fake_credentials(database_url, encryption_key):
        return GoogleCalendarCredentials(calendar_id="primary", refresh_token=_REFRESH)

    def fake_refresh(**kwargs):
        refreshes.append(kwargs)
        return TokenSet(access_token=_BEARER)

    def fake_freebusy(*, calendar_id, access_token, time_min, time_max):
        freebusy_calls.append((calendar_id, access_token, time_min, time_max))
        return [IntegrationBusyInterval(start=time_min, end=time_min + timedelta(hours=1))]

    monkeypatch.setattr(busy_time, "load_google_credentials", fake_credentials)
    monkeypatch.setattr(busy_time, "refresh_access_token", fake_refresh)
    monkeypatch.setattr(busy_time, "freebusy", fake_freebusy)

    factory = busy_time.make_busy_reader_factory(
        database_url=_DATABASE_URL,
        encryption_key=_ENC_MATERIAL,
        client_id=_APP_ID,
        client_secret=_APP_SHARED,
    )
    reader = factory()

    intervals = reader(NOW, NOW + timedelta(days=30))

    # The integration intervals are mapped onto the cache's ``BusyInterval``s.
    assert intervals == [BusyInterval(start=NOW, end=NOW + timedelta(hours=1))]
    # The access token is refreshed once when the reader is built, not per read.
    assert len(refreshes) == 1
    assert refreshes[0]["refresh_token"] == _REFRESH
    assert refreshes[0]["client_id"] == _APP_ID
    assert refreshes[0]["client_secret"] == _APP_SHARED
    # The reader closes over the calendar id and the fresh token, passing the window through.
    assert freebusy_calls == [("primary", _BEARER, NOW, NOW + timedelta(days=30))]


def test_make_busy_reader_factory_returns_none_on_read_failure(monkeypatch):
    def fake_credentials(database_url, encryption_key):
        return GoogleCalendarCredentials(calendar_id="primary", refresh_token=_REFRESH)

    def fake_refresh(**kwargs):
        return TokenSet(access_token=_BEARER)

    def boom_freebusy(**kwargs):
        raise RuntimeError("network down")

    monkeypatch.setattr(busy_time, "load_google_credentials", fake_credentials)
    monkeypatch.setattr(busy_time, "refresh_access_token", fake_refresh)
    monkeypatch.setattr(busy_time, "freebusy", boom_freebusy)

    reader = busy_time.make_busy_reader_factory(
        database_url=_DATABASE_URL,
        encryption_key=_ENC_MATERIAL,
        client_id=_APP_ID,
        client_secret=_APP_SHARED,
    )()

    assert reader(NOW, NOW + timedelta(days=30)) is None


def test_register_senders_registers_busy_reader_factory():
    busy_time._reader_factory = None

    wiring.register_senders(
        Settings(
            database_url=_DATABASE_URL,
            encryption_key=SecretStr(_ENC_MATERIAL),
            google_client_id=_APP_ID,
            google_client_secret=SecretStr(_APP_SHARED),
        )
    )

    assert busy_time._reader_factory is not None


# --------------------------------------------------------------------------- run


@pytest.mark.req("P7")
def test_run_skips_when_lock_held(applied_migrations, caplog):
    def factory():
        raise AssertionError("the reader factory must not be called while locked")

    busy_time.register_busy_reader_factory(factory)
    caplog.set_level(logging.INFO)
    caplog.handler.setFormatter(JsonFormatter())

    with try_advisory_lock(applied_migrations, "busy_time"):
        result = busy_time.run(applied_migrations, NOW)

    # All-zero poll: nothing checked or flagged and no read failure recorded.
    assert (result.read_failed, result.checked, result.flagged) == (False, 0, 0)
    assert "skipped" in caplog.text.lower()


@pytest.mark.req("UC-005.AC5")
@pytest.mark.req("P7")
def test_run_flags_affected_appointments_through_the_registered_factory(applied_migrations):
    _seed_booked(applied_migrations, "APT-0001", FRIDAY_14, "event-1")
    _seed_booked(applied_migrations, "APT-0002", FRIDAY_14 + timedelta(minutes=30), "event-2")

    def reader(time_min, time_max):
        return [BusyInterval(FRIDAY_14, FRIDAY_14 + timedelta(hours=2))]

    busy_time.register_busy_reader_factory(lambda: reader)

    result = busy_time.run(applied_migrations, NOW)

    assert (result.read_failed, result.checked, result.flagged) == (False, 2, 2)
    assert _flagged(applied_migrations, "APT-0001") is True
    assert _flagged(applied_migrations, "APT-0002") is True


# --------------------------------------------------------------------------- S-025 S4


@pytest.mark.req("UC-004.AC2")
def test_make_busy_reader_factory_detects_grant_revoked(applied_migrations, monkeypatch):
    _seed_connected_and_settings(applied_migrations)

    monkeypatch.setattr(
        busy_time,
        "load_google_credentials",
        lambda database_url, encryption_key: GoogleCalendarCredentials(
            calendar_id="primary", refresh_token=_REFRESH
        ),
    )

    def revoked_refresh(**kwargs):
        raise senders.GrantRevoked("invalid_grant")

    monkeypatch.setattr(busy_time, "refresh_access_token", revoked_refresh)

    factory = busy_time.make_busy_reader_factory(
        database_url=applied_migrations,
        encryption_key=_ENC_MATERIAL,
        client_id=_APP_ID,
        client_secret=_APP_SHARED,
    )
    reader = factory()

    # Degrades to the unavailable reader instead of raising out of the run.
    assert reader(NOW, NOW + timedelta(days=30)) is None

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
