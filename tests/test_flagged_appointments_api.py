"""Flagged-appointments list (S3) — repository, service, mapping and the O2 endpoint.

Covers ``app.repository.owner_settings.load_flagged_upcoming`` (Booked, flagged, still-upcoming
rows in ``start_time, reference`` order), ``app.service.settings.list_flagged_appointments`` (a
thin wrapper over that read), and ``GET /ui/api/settings/flagged``, which is owner-only (``401``
without a session) and returns the EX-WEB-4 shape — customer name, phone, email and the
appointment's date/time in the business time zone — over the upcoming flagged appointments,
``phone`` rendering as ``""`` when the customer left none (UC-005.AC5).
"""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pyotp
import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient

from app.canonical import Appointment, AppointmentStatus
from app.config import Settings
from app.main import create_app
from app.mapping.web_ui import to_flagged_appointments_view
from app.repository import tables
from app.repository.owner_settings import load_flagged_upcoming
from app.service import owner_auth
from app.service import settings as settings_service

EMAIL = "owner@example.com"
_PHRASE = "correct horse battery staple"

TIMEZONE = "America/New_York"
_PHONE = "01234 567890"
_ADDRESS = "1 Main Street, New York"
_NOTIFY = "owner@example.com"


@pytest.fixture(autouse=True)
def _empty_tables(applied_migrations, clean_auth_tables):
    # ``clean_auth_tables`` empties owner_account/sessions/audit_log; also clear the
    # settings-side tables so each test starts from a clean view.
    with sa.create_engine(applied_migrations).connect() as conn:
        with conn.begin():
            conn.execute(sa.delete(tables.appointments))
            conn.execute(sa.delete(tables.google_connection))
            conn.execute(sa.delete(tables.settings))
    yield


def _client(url: str) -> TestClient:
    # https: the session cookie is Secure, so a plain-http client would never send it back.
    return TestClient(create_app(Settings(database_url=url)), base_url="https://testserver")


def _key(url: str) -> str:
    return Settings(database_url=url).encryption_key.get_secret_value()


def _seed_owner(url: str):
    return owner_auth.create_owner(url, EMAIL, _PHRASE, _key(url), datetime.now(UTC))


def _login(client: TestClient, url: str):
    creation = _seed_owner(url)
    response = client.post(
        "/ui/api/login",
        json={"email": EMAIL, "password": _PHRASE, "code": pyotp.TOTP(creation.totp_secret).now()},
    )
    assert response.status_code == 200
    return response


def _seed_settings(url: str, *, business_timezone: str = TIMEZONE) -> None:
    with sa.create_engine(url).connect() as conn:
        with conn.begin():
            conn.execute(
                sa.insert(tables.settings).values(
                    business_timezone=business_timezone,
                    slot_length_minutes=30,
                    business_phone=_PHONE,
                    business_address=_ADDRESS,
                    owner_notification_email=_NOTIFY,
                )
            )


def _seed_appointment(
    url: str,
    reference: str,
    start_time: datetime,
    *,
    flagged: bool = False,
    status: str = "Booked",
    customer_name: str = "A. Customer",
    customer_phone: str | None = "01234 567890",
    customer_email: str = "customer@example.com",
) -> None:
    with sa.create_engine(url).connect() as conn:
        with conn.begin():
            conn.execute(
                sa.insert(tables.appointments).values(
                    reference=reference,
                    start_time=start_time,
                    end_time=start_time + timedelta(minutes=30),
                    status=status,
                    customer_name=customer_name,
                    customer_email=customer_email,
                    customer_phone=customer_phone,
                    note=None,
                    reminder_choice="15_min",
                    reminder_status="Pending",
                    created_at=start_time - timedelta(hours=3),
                    google_event_id="event-1",
                    google_sync_status="Synced",
                    flagged=flagged,
                )
            )


def _seed_flagged_appointment(url: str, reference: str, start_time: datetime) -> None:
    _seed_appointment(url, reference, start_time, flagged=True)


# ----------------------------------------------------------- repository + service reads


def test_load_flagged_upcoming_filters_and_orders(applied_migrations):
    now = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)

    # Included, out of order to prove ``start_time`` ordering.
    _seed_flagged_appointment(applied_migrations, "APT-0002", now + timedelta(hours=2))
    _seed_flagged_appointment(applied_migrations, "APT-0001", now + timedelta(hours=1))
    # Excluded: already started.
    _seed_flagged_appointment(applied_migrations, "APT-0003", now - timedelta(hours=1))
    # Excluded: Booked but not flagged.
    _seed_appointment(applied_migrations, "APT-0004", now + timedelta(hours=3))
    # Excluded: flagged but not Booked.
    _seed_appointment(
        applied_migrations, "APT-0005", now + timedelta(hours=4), flagged=True, status="Cancelled"
    )

    with sa.create_engine(applied_migrations).connect() as conn:
        result = load_flagged_upcoming(conn, now)

    assert [a.reference for a in result] == ["APT-0001", "APT-0002"]
    assert all(a.flagged for a in result)
    assert all(a.status == AppointmentStatus.BOOKED for a in result)
    assert all(a.start_time >= now for a in result)


def test_list_flagged_appointments_service_wraps_repository(applied_migrations):
    now = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)
    _seed_flagged_appointment(applied_migrations, "APT-0001", now + timedelta(hours=1))

    result = settings_service.list_flagged_appointments(applied_migrations, now)

    assert [a.reference for a in result] == ["APT-0001"]
    assert isinstance(result[0], Appointment)


# ---------------------------------------------------------------- EX-WEB-4 mapping


@pytest.mark.req("UC-005.AC5")
def test_to_flagged_appointments_view_renders_friday_in_business_zone_and_empty_phone():
    # EX-WEB-4's Friday 4 December 19:00Z is 14:00 in America/New_York (EST, UTC-5).
    view = to_flagged_appointments_view(
        appointments=[
            {
                "reference": "APT-0001",
                "customer_name": "A. Customer",
                "customer_phone": "01234 567890",
                "customer_email": "a@example.com",
                "start_time": "2026-12-04T19:00:00Z",
            },
            {
                "reference": "APT-0002",
                "customer_name": "B. Customer",
                "customer_phone": None,
                "customer_email": "b@example.com",
                "start_time": "2026-12-04T20:00:00Z",
            },
        ],
        timezone=TIMEZONE,
    )

    assert view == {
        "flaggedAppointments": [
            {
                "name": "A. Customer",
                "phone": "01234 567890",
                "email": "a@example.com",
                "dateTime": "Friday 4 December, 14:00",
            },
            {
                "name": "B. Customer",
                "phone": "",
                "email": "b@example.com",
                "dateTime": "Friday 4 December, 15:00",
            },
        ]
    }


# ------------------------------------------------------------------------ endpoint


@pytest.mark.req("UC-005.AC5")
def test_settings_flagged_get_401_without_session(applied_migrations):
    with _client(applied_migrations) as client:
        response = client.get("/ui/api/settings/flagged")
    assert response.status_code == 401


@pytest.mark.req("UC-005.AC5")
def test_settings_flagged_get_returns_flaggged_rows_in_business_timezone(applied_migrations):
    _seed_settings(applied_migrations)

    now = datetime.now(UTC)
    first = now + timedelta(days=2)
    second = first + timedelta(hours=1)

    _seed_flagged_appointment(applied_migrations, "APT-0001", first)
    _seed_appointment(
        applied_migrations,
        "APT-0002",
        second,
        flagged=True,
        customer_name="B. Customer",
        customer_phone=None,
        customer_email="b@example.com",
    )

    zone = ZoneInfo(TIMEZONE)
    first_local = first.astimezone(zone)
    second_local = second.astimezone(zone)
    first_dt = f"{first_local:%A} {first_local.day} {first_local:%B}, {first_local:%H:%M}"
    second_dt = f"{second_local:%A} {second_local.day} {second_local:%B}, {second_local:%H:%M}"

    with _client(applied_migrations) as client:
        _login(client, applied_migrations)
        response = client.get("/ui/api/settings/flagged")

    assert response.status_code == 200
    assert response.json() == {
        "flaggedAppointments": [
            {
                "name": "A. Customer",
                "phone": "01234 567890",
                "email": "customer@example.com",
                "dateTime": first_dt,
            },
            {
                "name": "B. Customer",
                "phone": "",
                "email": "b@example.com",
                "dateTime": second_dt,
            },
        ]
    }


@pytest.mark.req("UC-005.AC5")
def test_settings_flagged_get_empty_when_none_flagged(applied_migrations):
    _seed_settings(applied_migrations)
    now = datetime.now(UTC)
    _seed_appointment(applied_migrations, "APT-0001", now + timedelta(days=1))  # not flagged

    with _client(applied_migrations) as client:
        _login(client, applied_migrations)
        response = client.get("/ui/api/settings/flagged")

    assert response.status_code == 200
    assert response.json() == {"flaggedAppointments": []}
