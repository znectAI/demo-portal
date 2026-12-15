"""Settings BFF routes (S3) — ``GET``/``POST /ui/api/settings`` + session CSRF token.

Covers the endpoint wiring: ``GET /ui/api/settings`` returns ``to_settings_view`` (the
EX-WEB-16 shape, with banner/action/timeZoneLocked per connection state) for an owner and
``401``/``403`` otherwise; ``POST /ui/api/settings`` saves and returns the updated view,
``422`` on an invalid slot length or (first-save) time zone in the EX-WEB-6 shape, and
``403`` without the ``X-CSRF-Token`` header; ``GET /ui/api/session`` now returns the
``csrfToken``. Every save writes one ``settings_change`` audit row.

The acceptance-criteria tests live here too: UC-004.AC3 (saving a slot length drives the
slot grid) and UC-004.AC4 (the time zone is set once, shown to customers in that zone and
the slot instants stay UTC, including after a reload restores the CSRF token).
"""

import hashlib
import json
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pyotp
import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.mapping.web_ui import to_slot_list_view
from app.repository import tables
from app.service import owner_auth, slot_list

EMAIL = "owner@example.com"
_PHRASE = "correct horse battery staple"

AMSTERDAM = "Europe/Amsterdam"
LONDON = "Europe/London"

_PHONE = "01234 567890"
_ADDRESS = "1 Main Street, Amsterdam"
_NOTIFY = "owner@example.com"

_RECONNECT_MESSAGE = (
    "Google Calendar is disconnected, so new bookings can't reach it. Reconnect it."
)

# Neutrally named placeholder for a session row's opaque CSRF value.
_CSRF = "x" * 32

# A local Monday morning the slot grid's 2-hour lead leaves plenty of room before midnight.
_LOCAL_NOW = datetime(2026, 11, 30, 8, 0)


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


def _settings_payload(**overrides) -> dict:
    payload = {
        "timeZone": AMSTERDAM,
        "slotLengthMinutes": 30,
        "businessPhone": _PHONE,
        "businessAddress": _ADDRESS,
        "notificationEmail": _NOTIFY,
    }
    payload.update(overrides)
    return payload


def _seed_settings(url: str, **overrides) -> None:
    row = {
        "business_timezone": AMSTERDAM,
        "slot_length_minutes": 30,
        "business_phone": _PHONE,
        "business_address": _ADDRESS,
        "owner_notification_email": _NOTIFY,
    }
    row.update(overrides)
    with sa.create_engine(url).connect() as conn:
        with conn.begin():
            conn.execute(sa.insert(tables.settings).values(**row))


def _seed_google_connection(url: str, *, status: str = "revoked") -> None:
    with sa.create_engine(url).connect() as conn:
        with conn.begin():
            conn.execute(
                sa.insert(tables.google_connection).values(
                    calendar_id="primary", oauth_refresh_token=None, connection_status=status
                )
            )


def _seed_flagged_appointment(url: str, reference: str, start_time: datetime) -> None:
    with sa.create_engine(url).connect() as conn:
        with conn.begin():
            conn.execute(
                sa.insert(tables.appointments).values(
                    reference=reference,
                    start_time=start_time,
                    end_time=start_time + timedelta(minutes=30),
                    status="Booked",
                    customer_name="Test Customer",
                    customer_email="customer@example.com",
                    reminder_choice="15_min",
                    reminder_status="Pending",
                    created_at=start_time - timedelta(hours=3),
                    google_sync_status="Pending",
                    flagged=True,
                )
            )


def _settings_change_rows(url: str) -> list[dict]:
    with sa.create_engine(url).connect() as conn:
        stmt = (
            sa.select(tables.audit_log)
            .where(tables.audit_log.c.event_type == "settings_change")
            .order_by(tables.audit_log.c.id)
        )
        return [dict(row) for row in conn.execute(stmt).mappings()]


# ---------------------------------------------------------------- GET /ui/api/settings


def test_settings_get_401_without_session(applied_migrations):
    with _client(applied_migrations) as client:
        response = client.get("/ui/api/settings")
    assert response.status_code == 401


def test_settings_get_403_wrong_role(applied_migrations):
    now = datetime.now(UTC)
    id_hash = hashlib.sha256(b"customer-session").hexdigest()
    with sa.create_engine(applied_migrations).connect() as conn:
        with conn.begin():
            conn.execute(
                sa.insert(tables.sessions).values(
                    id_hash=id_hash,
                    account_email="customer@example.com",
                    role="customer",
                    csrf_token=_CSRF,
                    created_at=now,
                    last_seen_at=now,
                )
            )

    with _client(applied_migrations) as client:
        client.cookies.set("session", "customer-session")
        response = client.get("/ui/api/settings")
    assert response.status_code == 403


def test_settings_get_200_returns_full_view(applied_migrations):
    _seed_settings(applied_migrations)
    _seed_google_connection(applied_migrations, status="revoked")
    now = datetime.now(UTC)
    _seed_flagged_appointment(applied_migrations, "APT-1", now + timedelta(days=1))
    _seed_flagged_appointment(applied_migrations, "APT-2", now + timedelta(days=2))

    with _client(applied_migrations) as client:
        _login(client, applied_migrations)
        response = client.get("/ui/api/settings")

    assert response.status_code == 200
    assert response.json() == {
        "banner": {"kind": "reconnectGoogle", "message": _RECONNECT_MESSAGE},
        "google": {"status": "Disconnected", "calendar": "primary", "action": "Reconnect"},
        "settings": {
            "timeZone": AMSTERDAM,
            "timeZoneLocked": True,
            "slotLengthMinutes": 30,
            "slotLengthOptions": [15, 30, 45, 60],
            "businessPhone": _PHONE,
            "businessAddress": _ADDRESS,
            "notificationEmail": _NOTIFY,
        },
        "flaggedCount": 2,
    }


def test_settings_get_200_with_no_settings_renders_defaults(applied_migrations):
    with _client(applied_migrations) as client:
        _login(client, applied_migrations)
        response = client.get("/ui/api/settings")

    assert response.status_code == 200
    body = response.json()
    assert body["banner"] is None
    assert body["google"]["action"] == "Connect"
    assert body["google"]["status"] == "Not connected"
    assert body["settings"] == {
        "timeZone": "",
        "timeZoneLocked": False,
        "slotLengthMinutes": 30,
        "slotLengthOptions": [15, 30, 45, 60],
        "businessPhone": "",
        "businessAddress": "",
        "notificationEmail": "",
    }
    assert body["flaggedCount"] == 0


# ---------------------------------------------------------------- GET /ui/api/session


@pytest.mark.req("NFR-8")
def test_session_endpoint_returns_csrf_token(applied_migrations):
    with _client(applied_migrations) as client:
        login = _login(client, applied_migrations)
        csrf = login.json()["csrfToken"]
        response = client.get("/ui/api/session")

    assert response.status_code == 200
    assert response.json() == {"email": EMAIL, "role": "owner", "csrfToken": csrf}


# ---------------------------------------------------------------- POST /ui/api/settings


def test_settings_post_401_without_session(applied_migrations):
    with _client(applied_migrations) as client:
        response = client.post("/ui/api/settings", json=_settings_payload())
    assert response.status_code == 401


def test_settings_post_403_without_csrf_header(applied_migrations):
    with _client(applied_migrations) as client:
        _login(client, applied_migrations)
        missing = client.post("/ui/api/settings", json=_settings_payload(slotLengthMinutes=45))
        wrong = client.post(
            "/ui/api/settings",
            json=_settings_payload(slotLengthMinutes=45),
            headers={"X-CSRF-Token": "wrong"},
        )
    assert missing.status_code == 403
    assert wrong.status_code == 403


def test_settings_post_saves_and_returns_updated_view(applied_migrations):
    with _client(applied_migrations) as client:
        login = _login(client, applied_migrations)
        csrf = login.json()["csrfToken"]
        response = client.post(
            "/ui/api/settings",
            json=_settings_payload(slotLengthMinutes=60, businessPhone="9876 543210"),
            headers={"X-CSRF-Token": csrf},
        )

    assert response.status_code == 200
    settings = response.json()["settings"]
    assert settings["slotLengthMinutes"] == 60
    assert settings["businessPhone"] == "9876 543210"
    assert settings["timeZoneLocked"] is True

    rows = _settings_change_rows(applied_migrations)
    assert len(rows) == 1
    assert rows[0]["event_type"] == "settings_change"
    assert rows[0]["actor_email"] == EMAIL


def test_settings_post_422_invalid_slot_length(applied_migrations):
    with _client(applied_migrations) as client:
        login = _login(client, applied_migrations)
        csrf = login.json()["csrfToken"]
        response = client.post(
            "/ui/api/settings",
            json=_settings_payload(slotLengthMinutes=20),
            headers={"X-CSRF-Token": csrf},
        )

    assert response.status_code == 422
    assert response.json() == {
        "fieldErrors": {
            "slotLengthMinutes": "Choose an appointment length of 15, 30, 45 or 60 minutes."
        }
    }


def test_settings_post_422_invalid_timezone(applied_migrations):
    with _client(applied_migrations) as client:
        login = _login(client, applied_migrations)
        csrf = login.json()["csrfToken"]
        response = client.post(
            "/ui/api/settings",
            json=_settings_payload(timeZone="Mars/Phobos"),
            headers={"X-CSRF-Token": csrf},
        )

    assert response.status_code == 422
    assert response.json() == {"fieldErrors": {"timeZone": "Choose a valid time zone."}}


# ------------------------------------------------- notification email (EX-WEB-6 / EX-WEB-17)


@pytest.mark.req("EX-WEB-6")
def test_ex_web_6_422_invalid_notification_email(applied_migrations):
    with _client(applied_migrations) as client:
        login = _login(client, applied_migrations)
        csrf = login.json()["csrfToken"]
        response = client.post(
            "/ui/api/settings",
            json=_settings_payload(notificationEmail="not-an-email"),
            headers={"X-CSRF-Token": csrf},
        )

    assert response.status_code == 422
    assert response.json() == {
        "fieldErrors": {
            "notificationEmail": "Enter a valid email address, like name@example.com."
        }
    }


@pytest.mark.req("EX-WEB-6", "EX-WEB-17")
def test_ex_web_6_422_invalid_email_and_slot_length_report_both(applied_migrations):
    with _client(applied_migrations) as client:
        login = _login(client, applied_migrations)
        csrf = login.json()["csrfToken"]
        response = client.post(
            "/ui/api/settings",
            json=_settings_payload(slotLengthMinutes=20, notificationEmail="not-an-email"),
            headers={"X-CSRF-Token": csrf},
        )

    assert response.status_code == 422
    # fieldErrors is an unordered dict; assert both keys with their exact messages.
    assert response.json() == {
        "fieldErrors": {
            "notificationEmail": "Enter a valid email address, like name@example.com.",
            "slotLengthMinutes": "Choose an appointment length of 15, 30, 45 or 60 minutes.",
        }
    }


@pytest.mark.req("EX-WEB-17")
def test_ex_web_17_valid_email_saves_and_echoes_back(applied_migrations):
    typed = "Owner.Name+Tag@Example.COM"
    with _client(applied_migrations) as client:
        login = _login(client, applied_migrations)
        csrf = login.json()["csrfToken"]
        response = client.post(
            "/ui/api/settings",
            json=_settings_payload(notificationEmail=typed),
            headers={"X-CSRF-Token": csrf},
        )

    assert response.status_code == 200
    assert response.json()["settings"]["notificationEmail"] == typed

    # The stored value is the address as typed, not the validator's normalised form.
    with sa.create_engine(applied_migrations).connect() as conn:
        stored = conn.execute(sa.select(tables.settings.c.owner_notification_email)).scalar_one()
    assert stored == typed


# ---------------------------------------------------------------- UC-004.AC3


@pytest.mark.req("UC-004.AC3")
def test_ac3_saving_slot_length_drives_the_slot_grid(applied_migrations):
    _seed_settings(applied_migrations, slot_length_minutes=30)

    with _client(applied_migrations) as client:
        login = _login(client, applied_migrations)
        csrf = login.json()["csrfToken"]
        response = client.post(
            "/ui/api/settings",
            json=_settings_payload(slotLengthMinutes=45),
            headers={"X-CSRF-Token": csrf},
        )
        assert response.status_code == 200
        assert response.json()["settings"]["slotLengthMinutes"] == 45
        assert client.get("/ui/api/settings").json()["settings"]["slotLengthMinutes"] == 45

    # The saved row is what the slot list reads: offered slots are now 45 minutes long,
    # still starting on the hour/half-hour grid (R-RULE-2).
    saved = slot_list.get_settings(applied_migrations)
    assert saved.slot_length_minutes == 45
    slots = slot_list.compute_slots(
        timezone=saved.business_timezone,
        slot_length_minutes=saved.slot_length_minutes,
        now=_LOCAL_NOW,
    )
    assert slots
    for slot in slots:
        assert slot.end_time - slot.start_time == timedelta(minutes=45)
        local = slot.start_time.astimezone(ZoneInfo(saved.business_timezone))
        assert local.minute in (0, 30)

    # The save is audited as the single changed field (old 30 → new 45).
    detail = json.loads(_settings_change_rows(applied_migrations)[0]["detail"])
    assert detail == {"slot_length_minutes": {"old": 30, "new": 45}}


# ---------------------------------------------------------------- UC-004.AC4


@pytest.mark.req("UC-004.AC4")
def test_ac4_timezone_is_set_once_and_kept_on_resave(applied_migrations):
    with _client(applied_migrations) as client:
        login = _login(client, applied_migrations)
        csrf = login.json()["csrfToken"]

        first = client.post(
            "/ui/api/settings",
            json=_settings_payload(timeZone=AMSTERDAM),
            headers={"X-CSRF-Token": csrf},
        )
        assert first.status_code == 200
        assert first.json()["settings"]["timeZone"] == AMSTERDAM
        assert first.json()["settings"]["timeZoneLocked"] is True

        second = client.post(
            "/ui/api/settings",
            json=_settings_payload(timeZone=LONDON),
            headers={"X-CSRF-Token": csrf},
        )
        assert second.status_code == 200
        assert second.json()["settings"]["timeZone"] == AMSTERDAM
        assert second.json()["settings"]["timeZoneLocked"] is True

    with sa.create_engine(applied_migrations).connect() as conn:
        stored_zone = conn.execute(sa.select(tables.settings.c.business_timezone)).scalar_one()
    assert stored_zone == AMSTERDAM


@pytest.mark.req("UC-004.AC4")
def test_ac4_times_show_in_the_business_zone_and_store_utc(applied_migrations):
    _seed_settings(applied_migrations, business_timezone=AMSTERDAM)

    # The slot list reads the *saved* zone; 09:00Z on 1 December is 10:00 local in
    # Amsterdam (CET, UTC+1), while the slot instants themselves stay aware UTC.
    saved = slot_list.get_settings(applied_migrations)
    assert saved.business_timezone == AMSTERDAM
    slot = slot_list.Slot(
        start_time=datetime(2026, 12, 1, 9, 0, tzinfo=UTC),
        end_time=datetime(2026, 12, 1, 9, 30, tzinfo=UTC),
    )
    view = to_slot_list_view([slot], timezone=saved.business_timezone, business_phone=_PHONE)
    assert view["days"][0]["times"] == ["10:00"]
    assert slot.start_time.utcoffset() == timedelta(0)


@pytest.mark.req("UC-004.AC4")
def test_ac4_save_after_reload_restores_the_csrf_token(applied_migrations):
    with _client(applied_migrations) as client:
        _login(client, applied_migrations)

        # A reload loses the in-memory CSRF token; the web client re-reads it from /session.
        session = client.get("/ui/api/session")
        assert session.status_code == 200
        csrf = session.json()["csrfToken"]

        response = client.post(
            "/ui/api/settings",
            json=_settings_payload(timeZone=AMSTERDAM),
            headers={"X-CSRF-Token": csrf},
        )

    assert response.status_code == 200
    assert response.json()["settings"]["timeZone"] == AMSTERDAM
    assert response.json()["settings"]["timeZoneLocked"] is True
    assert _settings_change_rows(applied_migrations)[0]["actor_email"] == EMAIL
