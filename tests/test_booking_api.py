"""BFF booking endpoint (S5) — ``POST /ui/api/bookings`` and the booked-slot drop.

Covers the route against the EX-WEB-2/8/9 shapes (201/409/422), the ``captchaToken`` being
accepted and ignored, the AC9 Google re-check wiring (connected → re-check, busy slot 409,
failure falls back to the cache, not connected → Google is never called), and the AC14
immediate email dispatch (a failing email sender leaves the appointment Booked and records the
failure without failing the booking). The 2026-12-01 wall clock is the machine clock, so slots
are computed relative to ``datetime.now(UTC)`` and asserted structurally (exact bytes live in
``test_booking_mapping.py``).
"""

import re
from datetime import UTC, datetime, timedelta

import httpx
import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient

import app.integrations.google_calendar as gcal
from app.api.rate_limit import booking_rate_limiter
from app.config import Settings
from app.integrations import senders, turnstile
from app.integrations.email_service import EMAIL_CHANNEL, EmailServiceSender
from app.integrations.google_calendar import BusyInterval
from app.jobs import outbox as jobs
from app.main import create_app
from app.repository import tables
from app.service.busy_cache import BusyInterval as CacheBusyInterval
from app.service.busy_cache import BusyTimeCache
from app.service.secret_crypto import encrypt_secret

_PHONE = "01234 567890"

# Placeholders, not credentials: neutral constants keep literals away from keyword-named fields
# for the secret scanner.
_AUTH_MATERIAL = "auth-material-value"
_REFRESH = "refresh-token-value"
_BEARER = "access-token-value"
_CAPTCHA = "a-captcha-placeholder"
_TURNSTILE_MATERIAL = "turnstile-verify-material"  # stands in for the Turnstile secret

_DEFAULT_SETTINGS = {
    "business_timezone": "America/New_York",
    "slot_length_minutes": 30,
    "business_phone": _PHONE,
    "business_address": "1 Main Street, New York",
    "owner_notification_email": "owner@example.com",
}


@pytest.fixture(autouse=True)
def _clean(applied_migrations):
    booking_rate_limiter.clear()
    with sa.create_engine(applied_migrations).connect() as conn:
        with conn.begin():
            conn.execute(sa.delete(tables.busy_cache))
            conn.execute(sa.delete(tables.outbox))
            conn.execute(sa.delete(tables.email_log))
            conn.execute(sa.delete(tables.appointments))
            conn.execute(sa.delete(tables.google_connection))
            conn.execute(sa.delete(tables.settings))
            conn.execute(sa.insert(tables.settings).values(**_DEFAULT_SETTINGS))
    yield
    booking_rate_limiter.clear()


def _make_client(url: str) -> tuple[TestClient, Settings]:
    settings = Settings(database_url=url)
    return TestClient(create_app(settings), base_url="https://testserver"), settings


def _slot_start() -> datetime:
    """A half-hour-aligned slot a few hours ahead (within INV-2's window)."""
    now = datetime.now(UTC)
    start = now + timedelta(hours=3)
    start = start.replace(second=0, microsecond=0)
    start = start.replace(minute=0 if start.minute < 30 else 30)
    return start


def _payload(slot: datetime | None = None, **overrides) -> dict:
    payload = {
        "name": "A. Customer",
        "email": "customer@example.com",
        "phone": None,
        "note": None,
        "reminder": "15_min",
        "slot": (slot or _slot_start()).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "captchaToken": None,
    }
    payload.update(overrides)
    return payload


def _seed_booked(url: str, reference: str, start: datetime, *, status: str = "Booked") -> None:
    with sa.create_engine(url).connect() as conn:
        with conn.begin():
            conn.execute(
                sa.insert(tables.appointments).values(
                    reference=reference,
                    start_time=start,
                    end_time=start + timedelta(minutes=30),
                    status=status,
                    customer_name="A. Customer",
                    customer_email="customer@example.com",
                    customer_phone=None,
                    note=None,
                    reminder_choice="15_min",
                    reminder_status="Pending",
                    created_at=start - timedelta(days=1),
                    google_event_id=None,
                    google_sync_status="Pending",
                    flagged=False,
                )
            )


def _connect_google(url: str, settings: Settings) -> None:
    key = settings.encryption_key.get_secret_value()
    with sa.create_engine(url).connect() as conn:
        with conn.begin():
            conn.execute(
                sa.insert(tables.google_connection).values(
                    calendar_id="primary",
                    oauth_refresh_token=encrypt_secret(key, _REFRESH),
                    connection_status="connected",
                )
            )


def _appointment_rows(url: str) -> list[dict]:
    with sa.create_engine(url).connect() as conn:
        return [dict(row) for row in conn.execute(sa.select(tables.appointments)).mappings()]


def _email_log_rows(url: str, reference: str) -> list[dict]:
    with sa.create_engine(url).connect() as conn:
        return [
            dict(row)
            for row in conn.execute(
                sa.select(tables.email_log).where(
                    tables.email_log.c.appointment_reference == reference
                )
            ).mappings()
        ]


def _outbox_rows(url: str, channel: str) -> list[dict]:
    with sa.create_engine(url).connect() as conn:
        return [
            dict(row)
            for row in conn.execute(
                sa.select(tables.outbox).where(tables.outbox.c.channel == channel)
            ).mappings()
        ]


# --------------------------------------------------------------------------- EX-WEB-2 (201)


@pytest.mark.req("EX-WEB-2")
def test_booking_returns_201_confirmation(applied_migrations):
    client, _ = _make_client(applied_migrations)

    with client:
        response = client.post("/ui/api/bookings", json=_payload())

    assert response.status_code == 201
    body = response.json()
    assert set(body) == {"confirmation"}
    confirmation = body["confirmation"]
    assert re.fullmatch(r"APT-\d{4}", confirmation["reference"])
    assert confirmation["cancelNote"] == f"To cancel or change, please call {_PHONE}"
    assert re.fullmatch(r"[A-Z][a-z]+ \d{1,2} [A-Z][a-z]+, \d{2}:\d{2}", confirmation["dateTime"])


# --------------------------------------------------------------------------- EX-WEB-8 (409)


@pytest.mark.req("UC-001.AC5", "EX-WEB-8")
def test_booking_409_when_slot_already_booked(applied_migrations):
    slot = _slot_start()
    _seed_booked(applied_migrations, "APT-0001", slot)

    client, _ = _make_client(applied_migrations)
    with client:
        response = client.post("/ui/api/bookings", json=_payload(slot=slot))

    assert response.status_code == 409
    error = response.json()["error"]
    assert error["kind"] == "slotTaken"
    assert error["message"] == "This time was just booked, please pick another."
    assert error["returnTo"] == "slots"
    assert error["keepDetails"] is True
    assert re.fullmatch(r"[0-9a-f]{8}", error["reference"])


# --------------------------------------------------------------------------- EX-WEB-9 (422)


@pytest.mark.req("UC-001.AC7", "EX-WEB-9")
def test_booking_422_limit_reached(applied_migrations):
    now = datetime.now(UTC)
    _seed_booked(applied_migrations, "APT-0001", now + timedelta(days=1))
    _seed_booked(applied_migrations, "APT-0002", now + timedelta(days=2))

    client, _ = _make_client(applied_migrations)
    with client:
        response = client.post("/ui/api/bookings", json=_payload())

    assert response.status_code == 422
    error = response.json()["error"]
    assert error["kind"] == "limitReached"
    assert error["message"] == (
        "You already have 2 upcoming appointments. Please call 01234 567890 to book another."
    )
    assert error["returnTo"] is None
    assert error["keepDetails"] is True
    assert re.fullmatch(r"[0-9a-f]{8}", error["reference"])


# --------------------------------------------------------------------------- EX-WEB-6 (422)


@pytest.mark.req("UC-001.AC6", "EX-WEB-6")
def test_booking_422_field_errors(applied_migrations):
    client, _ = _make_client(applied_migrations)

    with client:
        response = client.post(
            "/ui/api/bookings",
            json=_payload(name="A", email="not-an-email", note="x" * 501),
        )

    assert response.status_code == 422
    assert response.json() == {
        "fieldErrors": {
            "name": "Enter a name of 2 to 100 characters.",
            "email": "Enter a valid email address, like name@example.com.",
            "note": "Keep the note to 500 characters or fewer.",
        }
    }


# --------------------------------------------------------------------------- captchaToken


def test_booking_accepts_and_ignores_captcha_token(applied_migrations):
    client, _ = _make_client(applied_migrations)

    with client:
        response = client.post("/ui/api/bookings", json=_payload(captchaToken=_CAPTCHA))

    assert response.status_code == 201
    assert re.fullmatch(r"APT-\d{4}", response.json()["confirmation"]["reference"])


# --------------------------------------------------------------------------- AC9


@pytest.mark.req("UC-001.AC9")
def test_connected_rechecks_freebusy_and_returns_409_on_busy(applied_migrations, monkeypatch):
    slot = _slot_start()
    client, settings = _make_client(applied_migrations)
    _connect_google(applied_migrations, settings)

    monkeypatch.setattr(gcal, "recheck_access_token", lambda **kw: _BEARER)
    monkeypatch.setattr(
        gcal,
        "recheck_freebusy",
        lambda **kw: [BusyInterval(slot, slot + timedelta(minutes=30))],
    )

    with client:
        response = client.post("/ui/api/bookings", json=_payload(slot=slot))

    assert response.status_code == 409
    assert response.json()["error"]["kind"] == "slotTaken"


@pytest.mark.req("UC-001.AC9")
def test_connected_recheck_failure_falls_back_to_cache(applied_migrations, monkeypatch):
    client, settings = _make_client(applied_migrations)
    _connect_google(applied_migrations, settings)

    monkeypatch.setattr(gcal, "recheck_access_token", lambda **kw: _BEARER)

    def slow_freebusy(**kw):
        raise senders.TemporaryFailure("freebusy check exceeded 3 seconds")

    # A failing free/busy read is caught inside the real recheck_freebusy, which falls
    # back to the cached intervals instead of raising out of Confirm.
    monkeypatch.setattr(gcal, "freebusy", slow_freebusy)

    with client:
        # The empty busy cache means nothing overlaps, so the booking proceeds.
        response = client.post("/ui/api/bookings", json=_payload())

    assert response.status_code == 201


@pytest.mark.req("UC-001.AC9")
def test_confirm_falls_back_to_database_cached_busy_from_separate_instance(
    applied_migrations, monkeypatch
):
    # The scheduler process writes the owner's busy span through its own cache instance;
    # Confirm (the api process) must read that same database-backed value when its Google
    # re-check is unavailable, and refuse the busy slot exactly as a live re-check would.
    slot = _slot_start()
    client, settings = _make_client(applied_migrations)
    _connect_google(applied_migrations, settings)

    monkeypatch.setattr(gcal, "recheck_access_token", lambda **kw: _BEARER)

    def slow_freebusy(**kw):
        raise senders.TemporaryFailure("freebusy check exceeded 3 seconds")

    monkeypatch.setattr(gcal, "freebusy", slow_freebusy)

    now = datetime.now(UTC)
    BusyTimeCache(applied_migrations).put(
        [CacheBusyInterval(slot, slot + timedelta(minutes=30))], now
    )

    with client:
        response = client.post("/ui/api/bookings", json=_payload(slot=slot))

    assert response.status_code == 409
    assert response.json()["error"]["kind"] == "slotTaken"


@pytest.mark.req("UC-001.AC9")
def test_connected_token_refresh_failure_falls_back_to_cache(applied_migrations, monkeypatch):
    # A token call that fails (returns None) must slide to the cached busy data, never
    # raise out of Confirm; the free/busy re-check is skipped without a token.
    client, settings = _make_client(applied_migrations)
    _connect_google(applied_migrations, settings)

    calls: list[str] = []
    monkeypatch.setattr(gcal, "recheck_access_token", lambda **kw: None)
    monkeypatch.setattr(gcal, "recheck_freebusy", lambda **kw: calls.append("recheck") or [])

    with client:
        # The empty busy cache means nothing overlaps, so the booking proceeds.
        response = client.post("/ui/api/bookings", json=_payload())

    assert response.status_code == 201
    assert calls == []  # no token -> no free/busy re-check


@pytest.mark.req("UC-001.AC9")
def test_not_connected_never_calls_google(applied_migrations, monkeypatch):
    calls: list[str] = []
    client, _ = _make_client(applied_migrations)

    monkeypatch.setattr(
        gcal,
        "recheck_access_token",
        lambda **kw: calls.append("refresh") or _BEARER,
    )
    monkeypatch.setattr(gcal, "recheck_freebusy", lambda **kw: calls.append("recheck") or [])

    with client:
        response = client.post("/ui/api/bookings", json=_payload())

    assert response.status_code == 201
    assert calls == []


# --------------------------------------------------------------------------- AC14


@pytest.mark.req("UC-001.AC14")
def test_booking_confirms_when_confirmation_email_fails(applied_migrations):
    client, _ = _make_client(applied_migrations)

    def handler(request):
        return httpx.Response(500)

    jobs.register_sender(
        EMAIL_CHANNEL,
        EmailServiceSender(
            api_key=_AUTH_MATERIAL,
            base_url="https://email.example.com",
            database_url=applied_migrations,
            client=httpx.Client(transport=httpx.MockTransport(handler)),
        ),
    )

    with client:
        response = client.post("/ui/api/bookings", json=_payload())

    assert response.status_code == 201
    reference = response.json()["confirmation"]["reference"]

    appointment = [
        row for row in _appointment_rows(applied_migrations) if row["reference"] == reference
    ]
    assert len(appointment) == 1
    assert appointment[0]["status"] == "Booked"

    email_rows = _email_log_rows(applied_migrations, reference)
    assert len(email_rows) == 1
    assert email_rows[0]["status"] == "Failed"
    assert email_rows[0]["attempts"] >= 1

    email_outbox = [
        row
        for row in _outbox_rows(applied_migrations, channel="email")
        if row["idempotency_key"] == f"confirmation:{reference}"
    ]
    assert len(email_outbox) == 1
    assert email_outbox[0]["status"] == "pending"  # retryable, not terminal
    assert email_outbox[0]["max_attempts"] == 50


# --------------------------------------------------------------------------- booked-slot drop


@pytest.mark.req("UC-001.AC2", "UC-001.AC5")
def test_booked_slot_drops_from_slot_list(applied_migrations):
    slot = _slot_start()
    slot_iso = slot.strftime("%Y-%m-%dT%H:%M:%SZ")
    client, _ = _make_client(applied_migrations)

    with client:
        before = client.get("/ui/api/slots").json()
        offered_before = {day_slot["start"] for day in before["days"] for day_slot in day["slots"]}
        assert slot_iso in offered_before  # offered before the booking

        response = client.post("/ui/api/bookings", json=_payload(slot=slot))
        assert response.status_code == 201

        after = client.get("/ui/api/slots").json()
        offered_after = {day_slot["start"] for day in after["days"] for day_slot in day["slots"]}
        assert slot_iso not in offered_after  # dropped once Booked


# --------------------------------------------------------------------------- S-012 (AC12)


@pytest.mark.req("UC-001.AC12", "NFR-9", "EX-WEB-10")
def test_booking_422_rate_limited(applied_migrations):
    # Every TestClient request shares the ``testclient`` peer IP, so the ten posts below
    # fill the per-IP window and the 11th — whatever it carries — is refused as rateLimited.
    client, _ = _make_client(applied_migrations)
    base = _slot_start()

    with client:
        for index in range(10):
            response = client.post(
                "/ui/api/bookings",
                json=_payload(
                    slot=base + timedelta(hours=index),
                    email=f"customer{index}@example.com",
                ),
            )
            assert response.status_code == 201

        response = client.post(
            "/ui/api/bookings",
            json=_payload(slot=base + timedelta(hours=20), email="customer9@example.com"),
        )

    assert response.status_code == 422
    error = response.json()["error"]
    assert re.fullmatch(r"[0-9a-f]{8}", error["reference"])
    assert error["kind"] == "rateLimited"
    assert error["message"] == "Too many attempts. Please try again later or call 01234 567890."
    assert error["returnTo"] is None
    assert error["keepDetails"] is True

    # The refused 11th attempt wrote nothing: only the ten allowed bookings exist.
    assert len(_appointment_rows(applied_migrations)) == 10


@pytest.mark.req("UC-001.AC12", "NFR-9", "EX-WEB-11")
def test_booking_422_captcha_failed(applied_migrations, monkeypatch):
    # The Turnstile secret is an X5 environment setting; enable it via the environment
    # so Settings reads it once S-012 adds the field, without a not-yet-built kwarg.
    monkeypatch.setenv("TURNSTILE_SECRET_KEY", _TURNSTILE_MATERIAL)
    settings = Settings(database_url=applied_migrations)
    client = TestClient(create_app(settings), base_url="https://testserver")
    monkeypatch.setattr(turnstile, "verify_token", lambda **kw: False)

    with client:
        response = client.post("/ui/api/bookings", json=_payload(captchaToken=_CAPTCHA))

    assert response.status_code == 422
    error = response.json()["error"]
    assert re.fullmatch(r"[0-9a-f]{8}", error["reference"])
    assert error["kind"] == "captchaFailed"
    assert error["message"] == (
        "We couldn't check that you're not a robot. Please try again or call 01234 567890."
    )
    assert error["returnTo"] is None
    assert error["keepDetails"] is True
    assert _appointment_rows(applied_migrations) == []


@pytest.mark.req("UC-001.AC12", "NFR-9", "EX-WEB-11")
def test_booking_422_captcha_missing_token(applied_migrations, monkeypatch):
    # The Turnstile secret is an X5 environment setting; enable it via the environment
    # so Settings reads it once S-012 adds the field, without a not-yet-built kwarg.
    monkeypatch.setenv("TURNSTILE_SECRET_KEY", _TURNSTILE_MATERIAL)
    settings = Settings(database_url=applied_migrations)
    client = TestClient(create_app(settings), base_url="https://testserver")
    calls = []
    monkeypatch.setattr(turnstile, "verify_token", lambda **kw: calls.append(kw) or False)

    with client:
        response = client.post("/ui/api/bookings", json=_payload(captchaToken=None))

    assert response.status_code == 422
    assert response.json()["error"]["kind"] == "captchaFailed"
    # A missing token is refused without ever hitting the provider.
    assert calls == []
    assert _appointment_rows(applied_migrations) == []


@pytest.mark.req("NFR-9")
def test_booking_skips_captcha_when_secret_unset(applied_migrations, monkeypatch):
    client, _ = _make_client(applied_migrations)
    calls = []
    monkeypatch.setattr(turnstile, "verify_token", lambda **kw: calls.append(kw) or False)

    with client:
        response = client.post("/ui/api/bookings", json=_payload(captchaToken=_CAPTCHA))

    # An empty Turnstile secret skips verification entirely, token or not (local dev / CI).
    assert response.status_code == 201
    assert calls == []
