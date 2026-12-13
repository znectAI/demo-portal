"""UC-004.AC2 end-to-end: revoked grant → alert + reconnect banner → reconnect → events.

Drives the real outbox dispatcher with the real ``GoogleCalendarEventSender`` wired to a
token callable that runs the real ``refresh_access_token`` against an ``httpx.MockTransport``
returning HTTP 400 ``{"error": "invalid_grant"}`` — no fake GrantRevoked-raising sender. Asserts
the detecting row stays pending, the connection is marked revoked, exactly one reconnect-alert
email row exists, and ``to_settings_view`` renders the reconnect banner; then it reconnects via
``connect_google_calendar`` and drains again to prove the pending event is created.
"""

import base64
import secrets
from datetime import UTC, datetime

import httpx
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
from app.integrations.google_calendar import (
    GOOGLE_CALENDAR_CHANNEL,
    GoogleCalendarEventSender,
    refresh_access_token,
)
from app.jobs import outbox as jobs
from app.mapping.google_calendar import to_google_event
from app.mapping.web_ui import to_settings_view
from app.observability import new_trace
from app.repository import db, tables
from app.repository import google_connection as google_connection_repo
from app.repository import outbox as repo
from app.repository import settings as settings_repo
from app.repository.appointments import insert_appointment
from app.repository.owner_settings import load_google_connection
from app.service.calendar_sync import CalendarSyncHandler
from app.service.google_connect import connect_google_calendar

NOW = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)
REFERENCE = "APT-0001"
OWNER_EMAIL = "owner@example.com"
TRACE_ID = "0af7651916cd43dd8448eb211c80319c"  # pragma: allowlist secret

# Neutral placeholders, never credentials.
_APP_ID = "app-client-id"
_APP_SHARED = "app-shared-value"  # stands in for client_secret
_BEARER = "access-token-value"  # stands in for access_token
_REFRESH = "refresh-token-value"  # stands in for refresh_token
_PLAIN_RECONNECT = "google-returned-reconnect-value"

_SETTINGS = {
    "business_timezone": "Europe/Amsterdam",
    "slot_length_minutes": 30,
    "business_phone": "01234 567890",
    "business_address": "1 Main Street",
    "owner_notification_email": OWNER_EMAIL,
}


def _key() -> str:
    return base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()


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


def _seed_connected(url: str) -> None:
    with db.transaction(url) as conn:
        google_connection_repo.upsert_google_connection(
            conn,
            calendar_id="primary",
            oauth_refresh_token="opaque-oauth-value",
            connection_status=GoogleConnectionStatus.CONNECTED,
        )


def _seed_appointment_and_google_row(url: str) -> None:
    with db.transaction(url) as conn:
        insert_appointment(conn, _appointment())
    new_trace(TRACE_ID)
    with db.transaction(url) as conn:
        repo.insert(
            conn,
            channel=GOOGLE_CALENDAR_CHANNEL,
            idempotency_key=REFERENCE,
            payload={"calendar_id": "primary", "event": to_google_event(_appointment())},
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


def _connection_status(url: str) -> str:
    with sa.create_engine(url).connect() as conn:
        return conn.execute(
            sa.select(tables.google_connection.c.connection_status)
        ).scalar_one()


def _load_appointment(url: str) -> dict:
    with sa.create_engine(url).connect() as conn:
        return dict(
            conn.execute(
                sa.select(tables.appointments).where(tables.appointments.c.reference == REFERENCE)
            )
            .mappings()
            .one()
        )


def _settings_view(url: str) -> dict:
    with sa.create_engine(url).connect() as conn:
        settings_model = settings_repo.load_settings(conn)
        connection_model = load_google_connection(conn)
    return to_settings_view(
        settings=settings_model.model_dump() if settings_model is not None else None,
        google_connection=(
            connection_model.model_dump() if connection_model is not None else None
        ),
        flagged_count=0,
    )


@pytest.mark.req("UC-004.AC2")
def test_ac2_revoked_grant_alerts_banners_and_reconnects(applied_migrations):
    _seed_connected(applied_migrations)
    _seed_appointment_and_google_row(applied_migrations)

    # Real sender: the token callable runs the real refresh against a 400 invalid_grant.
    def revoked_token_handler(request):
        return httpx.Response(400, json={"error": "invalid_grant"})

    revoked_token_client = httpx.Client(transport=httpx.MockTransport(revoked_token_handler))

    def revoked_get_access_token():
        return refresh_access_token(
            refresh_token=_REFRESH,
            client_id=_APP_ID,
            client_secret=_APP_SHARED,
            client=revoked_token_client,
        ).access_token

    revoked_sender = GoogleCalendarEventSender(
        get_access_token=revoked_get_access_token,
        client=httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(500))),
    )
    jobs.register_sender(GOOGLE_CALENDAR_CHANNEL, revoked_sender)
    jobs.register_sync(
        GOOGLE_CALENDAR_CHANNEL, CalendarSyncHandler(database_url=applied_migrations)
    )

    jobs.run(applied_migrations, NOW, limit=100)

    # The detecting row stays pending (retried), never parked or failed.
    google_rows = _channel_rows(applied_migrations, GOOGLE_CALENDAR_CHANNEL)
    assert google_rows[0]["status"] == "pending"
    assert google_rows[0]["attempts"] == 1

    # The connection is marked revoked and exactly one alert email is enqueued.
    assert _connection_status(applied_migrations) == "revoked"
    email_rows = _channel_rows(applied_migrations, "email")
    assert len(email_rows) == 1
    assert email_rows[0]["idempotency_key"] == f"alert:google-connection:{TRACE_ID}"
    assert email_rows[0]["payload"]["recipient"] == OWNER_EMAIL
    assert email_rows[0]["payload"]["email"]["subject"] == "Reconnect your Google Calendar"

    # The settings page now shows the reconnect banner.
    assert _settings_view(applied_migrations)["banner"]["kind"] == "reconnectGoogle"

    # Reconnect, which resets the still-pending row so the next drain recreates the event.
    connect_google_calendar(applied_migrations, _key(), refresh_token=_PLAIN_RECONNECT, now=NOW)
    reset_row = _channel_rows(applied_migrations, GOOGLE_CALENDAR_CHANNEL)[0]
    assert reset_row["status"] == "pending"
    assert reset_row["attempts"] == 0

    # Drain again with a succeeding token/event endpoint.
    def ok_token_handler(request):
        return httpx.Response(
            200, json={"access_token": _BEARER, "expires_in": 3600, "token_type": "Bearer"}
        )

    def ok_get_access_token():
        return refresh_access_token(
            refresh_token=_REFRESH,
            client_id=_APP_ID,
            client_secret=_APP_SHARED,
            client=httpx.Client(transport=httpx.MockTransport(ok_token_handler)),
        ).access_token

    def ok_event_handler(request):
        if request.method == "GET":
            return httpx.Response(200, json={"items": []})
        return httpx.Response(200, json={"id": "event-1"})

    ok_sender = GoogleCalendarEventSender(
        get_access_token=ok_get_access_token,
        client=httpx.Client(transport=httpx.MockTransport(ok_event_handler)),
    )
    jobs.register_sender(GOOGLE_CALENDAR_CHANNEL, ok_sender)

    jobs.run(applied_migrations, NOW, limit=100)

    appointment = _load_appointment(applied_migrations)
    assert appointment["google_sync_status"] == "Synced"
    assert appointment["google_event_id"] == "event-1"
    assert _channel_rows(applied_migrations, GOOGLE_CALENDAR_CHANNEL)[0]["status"] == "sent"