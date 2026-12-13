"""Privacy-request BFF routes (S-023, S4) — search/export/delete wiring.

Covers the three owner-only endpoints the plan adds under ``/ui/api/privacy``:

- ``GET /privacy/search?email=`` → ``200`` with the EX-WEB-18 view; ``401`` without a
  session; ``422`` on a missing/blank email.
- ``GET /privacy/export?email=`` → ``200`` ``text/csv`` with the ``customer-data.csv``
  filename; ``401``; ``422`` on a blank email. Data cells that lead with ``=``/``+``/
  ``-``/``@``/tab/CR are prefixed with a ``'`` (spreadsheet-formula guard) except plain
  phone numbers.
- ``POST /privacy/delete`` body ``{"email": ...}`` → ``200`` with the EX-WEB-20 view;
  ``401``; ``403`` without the ``X-CSRF-Token``; ``422`` for a missing email or an
  upcoming Booked appointment (the fixed cancel-in-Google message).

The acceptance-criteria scenarios (AC2–AC5) live in ``tests/test_privacy_requests.py``;
these tests pin the route contract itself.
"""

import csv
import io
from datetime import UTC, datetime, timedelta

import pyotp
import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.repository import tables
from app.service import owner_auth

OWNER = "owner@example.com"
_PHRASE = "correct horse battery staple"
CUSTOMER = "customer@example.com"

_DELETE_BLOCKED_MESSAGE = (
    "This customer has an upcoming appointment. Cancel it in Google Calendar first, then delete."
)


@pytest.fixture(autouse=True)
def _empty_tables(applied_migrations):
    with sa.create_engine(applied_migrations).connect() as conn:
        with conn.begin():
            conn.execute(sa.delete(tables.email_log))
            conn.execute(sa.delete(tables.audit_log))
            conn.execute(sa.delete(tables.appointments))
            conn.execute(sa.delete(tables.sessions))
            conn.execute(sa.delete(tables.owner_account))
            conn.execute(sa.delete(tables.settings))
    yield


def _client(url: str) -> TestClient:
    # https: the session cookie is Secure, so a plain-http client would never send it back.
    return TestClient(create_app(Settings(database_url=url)), base_url="https://testserver")


def _key(url: str) -> str:
    return Settings(database_url=url).encryption_key.get_secret_value()


def _seed_owner(url: str):
    return owner_auth.create_owner(url, OWNER, _PHRASE, _key(url), datetime.now(UTC))


def _login(client: TestClient, url: str):
    creation = _seed_owner(url)
    response = client.post(
        "/ui/api/login",
        json={"email": OWNER, "password": _PHRASE, "code": pyotp.TOTP(creation.totp_secret).now()},
    )
    assert response.status_code == 200
    return response


def _seed_settings(url: str) -> None:
    with sa.create_engine(url).connect() as conn:
        with conn.begin():
            conn.execute(
                sa.insert(tables.settings).values(
                    business_timezone="UTC",
                    slot_length_minutes=30,
                    business_phone="01234 567890",
                    business_address="1 Main Street",
                    owner_notification_email=OWNER,
                )
            )


def _insert_appointment(
    url: str,
    reference: str,
    start_time: datetime,
    *,
    status: str = "Booked",
    name: str = "A. Customer",
    email: str = CUSTOMER,
    phone: str | None = None,
    note: str | None = None,
    reminder_choice: str = "15_min",
    created_at: datetime | None = None,
) -> None:
    with sa.create_engine(url).connect() as conn:
        with conn.begin():
            conn.execute(
                sa.insert(tables.appointments).values(
                    reference=reference,
                    start_time=start_time,
                    end_time=start_time + timedelta(minutes=30),
                    status=status,
                    customer_name=name,
                    customer_email=email,
                    customer_phone=phone,
                    note=note,
                    reminder_choice=reminder_choice,
                    reminder_status="Pending",
                    created_at=created_at or start_time - timedelta(days=1),
                    google_event_id=None,
                    google_sync_status="Pending",
                    flagged=False,
                )
            )


def _insert_email_log(url: str, recipient: str) -> None:
    with sa.create_engine(url).connect() as conn:
        with conn.begin():
            conn.execute(
                sa.insert(tables.email_log).values(
                    appointment_reference=None,
                    type="confirmation",
                    recipient=recipient,
                    scheduled_time=datetime.now(UTC),
                    sent_time=datetime.now(UTC),
                    status="Sent",
                    attempts=1,
                    trace_id=None,
                )
            )


def _date_time(dt: datetime) -> str:
    """The EX-WEB-18 ``dateTime`` rendering in the business zone (fixed to UTC here)."""
    return f"{dt:%A} {dt.day} {dt:%B}, {dt:%H:%M}"


def _csv_rows(text: str) -> list[list[str]]:
    return list(csv.reader(io.StringIO(text)))


# ---------------------------------------------------------------- GET /privacy/search


def test_search_401_without_session(applied_migrations):
    with _client(applied_migrations) as client:
        response = client.get("/ui/api/privacy/search", params={"email": CUSTOMER})
    assert response.status_code == 401


def test_search_422_on_blank_email(applied_migrations):
    with _client(applied_migrations) as client:
        _login(client, applied_migrations)
        blank = client.get("/ui/api/privacy/search", params={"email": ""})
        missing = client.get("/ui/api/privacy/search")
    assert blank.status_code == 422
    assert missing.status_code == 422


def test_search_returns_ex_web_18_shape(applied_migrations):
    _seed_settings(applied_migrations)
    start = datetime.now(UTC) - timedelta(days=1)
    _insert_appointment(
        applied_migrations,
        "APT-0001",
        start,
        name="A. Customer",
        phone="01234 567890",
        note="Back pain",
    )

    with _client(applied_migrations) as client:
        _login(client, applied_migrations)
        response = client.get("/ui/api/privacy/search", params={"email": "Customer@Example.com"})

    assert response.status_code == 200
    assert response.json() == {
        "email": CUSTOMER,
        "count": 1,
        "appointments": [
            {
                "reference": "APT-0001",
                "dateTime": _date_time(start),
                "status": "Booked",
                "upcoming": False,
                "name": "A. Customer",
                "phone": "01234 567890",
                "note": "Back pain",
            },
        ],
        "canDelete": True,
        "deleteBlockedReason": None,
    }


# ---------------------------------------------------------------- GET /privacy/export


def test_export_401_without_session(applied_migrations):
    with _client(applied_migrations) as client:
        response = client.get("/ui/api/privacy/export", params={"email": CUSTOMER})
    assert response.status_code == 401


def test_export_422_on_blank_email(applied_migrations):
    with _client(applied_migrations) as client:
        _login(client, applied_migrations)
        response = client.get("/ui/api/privacy/export", params={"email": ""})
    assert response.status_code == 422


def test_export_returns_csv_content_type_filename_and_rows(applied_migrations):
    _seed_settings(applied_migrations)
    start = datetime(2026, 12, 1, 14, 0, tzinfo=UTC)
    _insert_appointment(
        applied_migrations,
        "APT-0001",
        start,
        name="A. Customer",
        phone="01234 567890",
        note="",
        reminder_choice="15_min",
        created_at=datetime(2026, 11, 27, 15, 12, tzinfo=UTC),
    )

    with _client(applied_migrations) as client:
        _login(client, applied_migrations)
        response = client.get("/ui/api/privacy/export", params={"email": CUSTOMER})

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    assert response.headers["content-disposition"] == 'attachment; filename="customer-data.csv"'
    rows = _csv_rows(response.text)
    assert rows[0] == [
        "reference",
        "date_time",
        "status",
        "name",
        "email",
        "phone",
        "note",
        "reminder",
        "created",
    ]
    assert rows[1] == [
        "APT-0001",
        "2026-12-01 14:00",
        "Booked",
        "A. Customer",
        CUSTOMER,
        "01234 567890",
        "",
        "15 minutes before",
        "2026-11-27 15:12",
    ]


def test_export_neutralises_formula_led_cells_but_keeps_plain_phone(applied_migrations):
    """The CSV writer's spreadsheet guard: `=`, `+`, `-`, `@`, tab and CR led cells get a
    ``'`` prefix, while a ``+``-led cell that is a plain phone number is left alone."""
    _seed_settings(applied_migrations)
    base = datetime(2026, 11, 1, 14, 0, tzinfo=UTC)
    cases = [
        ("APT-0001", "=1+1", None, None),
        ("APT-0002", "Normal Name", None, "-cmd|/C calc"),
        ("APT-0003", "Normal Name", None, "@cmd"),
        ("APT-0004", "Normal Name", None, "+SUM(1,2)"),
        ("APT-0005", "Normal Name", "+1 (555) 123-4567", ""),
        ("APT-0006", "Normal Name", None, "\tR=CMD"),
        ("APT-0007", "Normal Name", None, "\rX=CMD"),
    ]
    for i, (reference, name, phone, note) in enumerate(cases):
        _insert_appointment(
            applied_migrations,
            reference,
            base + timedelta(days=i),
            name=name,
            phone=phone,
            note=note,
        )

    with _client(applied_migrations) as client:
        _login(client, applied_migrations)
        response = client.get("/ui/api/privacy/export", params={"email": CUSTOMER})

    assert response.status_code == 200
    by_reference = {row[0]: row for row in _csv_rows(response.text)[1:]}
    assert by_reference["APT-0001"][3] == "'=1+1"
    assert by_reference["APT-0002"][6] == "'-cmd|/C calc"
    assert by_reference["APT-0003"][6] == "'@cmd"
    assert by_reference["APT-0004"][6] == "'+SUM(1,2)"
    # A plain phone number is never prefixed.
    assert by_reference["APT-0005"][5] == "+1 (555) 123-4567"
    assert by_reference["APT-0006"][6] == "'\tR=CMD"
    assert by_reference["APT-0007"][6] == "'\rX=CMD"


# ---------------------------------------------------------------- POST /privacy/delete


def test_delete_401_without_session(applied_migrations):
    with _client(applied_migrations) as client:
        response = client.post("/ui/api/privacy/delete", json={"email": CUSTOMER})
    assert response.status_code == 401


def test_delete_403_without_csrf_header(applied_migrations):
    with _client(applied_migrations) as client:
        _login(client, applied_migrations)
        missing = client.post("/ui/api/privacy/delete", json={"email": CUSTOMER})
        wrong = client.post(
            "/ui/api/privacy/delete", json={"email": CUSTOMER}, headers={"X-CSRF-Token": "wrong"}
        )
    assert missing.status_code == 403
    assert wrong.status_code == 403


def test_delete_422_on_missing_email(applied_migrations):
    with _client(applied_migrations) as client:
        login = _login(client, applied_migrations)
        csrf = login.json()["csrfToken"]
        response = client.post("/ui/api/privacy/delete", json={}, headers={"X-CSRF-Token": csrf})
    assert response.status_code == 422


def test_delete_422_blocked_with_fixed_message(applied_migrations):
    _seed_settings(applied_migrations)
    _insert_appointment(applied_migrations, "APT-0001", datetime.now(UTC) + timedelta(days=1))

    with _client(applied_migrations) as client:
        login = _login(client, applied_migrations)
        csrf = login.json()["csrfToken"]
        response = client.post(
            "/ui/api/privacy/delete",
            json={"email": CUSTOMER},
            headers={"X-CSRF-Token": csrf},
        )

    assert response.status_code == 422
    assert response.json() == {"status": 422, "title": _DELETE_BLOCKED_MESSAGE}


def test_delete_200_returns_ex_web_20_view(applied_migrations):
    _seed_settings(applied_migrations)
    _insert_appointment(applied_migrations, "APT-0001", datetime.now(UTC) - timedelta(days=1))

    with _client(applied_migrations) as client:
        login = _login(client, applied_migrations)
        csrf = login.json()["csrfToken"]
        response = client.post(
            "/ui/api/privacy/delete",
            json={"email": CUSTOMER},
            headers={"X-CSRF-Token": csrf},
        )

    assert response.status_code == 200
    assert response.json() == {
        "notice": (
            "Deleted the personal details on 1 appointments and 0 sent-email records "
            "for customer@example.com."
        )
    }
