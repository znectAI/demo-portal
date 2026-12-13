"""Privacy requests — acceptance criteria UC-007.AC2–AC5.

The end-to-end owner story, exercised through the BFF the O3 screen consumes: search by
email (case-insensitive, scoped to that customer, with the no-match shape), CSV download of
every stored field (with the spreadsheet-formula guard), delete-with-confirmation (the
S-021 anonymise transform + email-log deletion, refused while an upcoming Booked
appointment remains), and the audit trail (owner, time, action, count — never the
customer's email). Each test is tagged with the criterion it proves.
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
from app.repository import retention, tables
from app.service import owner_auth

OWNER = "owner@example.com"
_PHRASE = "correct horse battery staple"
CUSTOMER = "customer@example.com"
OTHER = "other@example.com"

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


def _audit_rows(url: str, event_type: str) -> list[dict]:
    with sa.create_engine(url).connect() as conn:
        rows = conn.execute(
            sa.select(tables.audit_log)
            .where(tables.audit_log.c.event_type == event_type)
            .order_by(tables.audit_log.c.id)
        )
        return [dict(row) for row in rows.mappings()]


def _load_appointment(url: str, reference: str) -> dict:
    with sa.create_engine(url).connect() as conn:
        return dict(
            conn.execute(
                sa.select(tables.appointments).where(tables.appointments.c.reference == reference)
            )
            .mappings()
            .one()
        )


# --------------------------------------------------------------------------- UC-007.AC2


@pytest.mark.req("UC-007.AC2")
def test_ac2_search_is_case_insensitive_and_lists_only_that_email(applied_migrations):
    _seed_settings(applied_migrations)
    now = datetime.now(UTC)
    cancelled = now - timedelta(days=2)
    past = now - timedelta(days=1)
    upcoming = now + timedelta(days=1)

    _insert_appointment(
        applied_migrations,
        "APT-0001",
        cancelled,
        status="Cancelled",
        name="Cancelled Customer",
        phone="111",
        note="cancelled note",
    )
    _insert_appointment(
        applied_migrations,
        "APT-0002",
        past,
        name="Past Customer",
        phone="222",
        note="past note",
    )
    _insert_appointment(
        applied_migrations,
        "APT-0003",
        upcoming,
        name="Upcoming Customer",
        phone="333",
        note="upcoming note",
    )
    _insert_appointment(
        applied_migrations,
        "APT-0004",
        now + timedelta(days=2),
        email=OTHER,
        name="Other Customer",
        phone="444",
        note="other note",
    )

    with _client(applied_migrations) as client:
        _login(client, applied_migrations)
        response = client.get("/ui/api/privacy/search", params={"email": "Customer@Example.com"})

    assert response.status_code == 200
    body = response.json()
    assert body["email"] == CUSTOMER
    assert body["count"] == 3
    assert body["canDelete"] is False
    assert body["deleteBlockedReason"] == _DELETE_BLOCKED_MESSAGE
    assert [a["reference"] for a in body["appointments"]] == ["APT-0001", "APT-0002", "APT-0003"]
    assert body["appointments"][0] == {
        "reference": "APT-0001",
        "dateTime": _date_time(cancelled),
        "status": "Cancelled",
        "upcoming": False,
        "name": "Cancelled Customer",
        "phone": "111",
        "note": "cancelled note",
    }
    assert body["appointments"][1] == {
        "reference": "APT-0002",
        "dateTime": _date_time(past),
        "status": "Booked",
        "upcoming": False,
        "name": "Past Customer",
        "phone": "222",
        "note": "past note",
    }
    assert body["appointments"][2] == {
        "reference": "APT-0003",
        "dateTime": _date_time(upcoming),
        "status": "Booked",
        "upcoming": True,
        "name": "Upcoming Customer",
        "phone": "333",
        "note": "upcoming note",
    }
    # No other customer's data leaks into the view.
    assert "APT-0004" not in response.text
    assert OTHER not in response.text
    assert "Other Customer" not in response.text


@pytest.mark.req("UC-007.AC2")
def test_ac2_search_with_no_match_reports_no_appointments(applied_migrations):
    _seed_settings(applied_migrations)
    _insert_appointment(applied_migrations, "APT-0001", datetime.now(UTC) - timedelta(days=1))

    with _client(applied_migrations) as client:
        _login(client, applied_migrations)
        response = client.get("/ui/api/privacy/search", params={"email": "nobody@example.com"})

    assert response.status_code == 200
    assert response.json() == {
        "email": "nobody@example.com",
        "count": 0,
        "appointments": [],
        "canDelete": True,
        "deleteBlockedReason": None,
    }


# --------------------------------------------------------------------------- UC-007.AC3


@pytest.mark.req("UC-007.AC3")
def test_ac3_export_returns_csv_of_every_stored_field(applied_migrations):
    _seed_settings(applied_migrations)
    _insert_appointment(
        applied_migrations,
        "APT-0001",
        datetime(2026, 11, 4, 16, 0, tzinfo=UTC),
        status="Cancelled",
        name="A. Customer",
        phone=None,
        note="Back pain",
        reminder_choice="none",
        created_at=datetime(2026, 10, 1, 9, 0, tzinfo=UTC),
    )
    _insert_appointment(
        applied_migrations,
        "APT-0002",
        datetime(2026, 12, 1, 14, 0, tzinfo=UTC),
        name="B. Customer",
        phone="01234 567890",
        note="",
        reminder_choice="15_min",
        created_at=datetime(2026, 11, 27, 15, 12, tzinfo=UTC),
    )
    _insert_appointment(
        applied_migrations,
        "APT-0003",
        datetime(2026, 12, 10, 9, 30, tzinfo=UTC),
        name="C. Customer",
        phone="07700 900123",
        note="Follow-up",
        reminder_choice="1_hour",
        created_at=datetime(2026, 12, 1, 8, 0, tzinfo=UTC),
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
    assert rows[1:] == [
        [
            "APT-0001",
            "2026-11-04 16:00",
            "Cancelled",
            "A. Customer",
            CUSTOMER,
            "",
            "Back pain",
            "No reminder",
            "2026-10-01 09:00",
        ],
        [
            "APT-0002",
            "2026-12-01 14:00",
            "Booked",
            "B. Customer",
            CUSTOMER,
            "01234 567890",
            "",
            "15 minutes before",
            "2026-11-27 15:12",
        ],
        [
            "APT-0003",
            "2026-12-10 09:30",
            "Booked",
            "C. Customer",
            CUSTOMER,
            "07700 900123",
            "Follow-up",
            "1 hour before",
            "2026-12-01 08:00",
        ],
    ]


@pytest.mark.req("UC-007.AC3")
def test_ac3_export_neutralises_formula_cells_but_not_plain_phone(applied_migrations):
    _seed_settings(applied_migrations)
    start = datetime(2026, 11, 1, 14, 0, tzinfo=UTC)
    _insert_appointment(
        applied_migrations,
        "APT-0001",
        start,
        name="=1+1",
        phone="+1 (555) 123-4567",
        note=None,
    )
    _insert_appointment(
        applied_migrations,
        "APT-0002",
        start + timedelta(days=1),
        name="A. Customer",
        phone=None,
        note="-cmd|/C calc",
    )

    with _client(applied_migrations) as client:
        _login(client, applied_migrations)
        response = client.get("/ui/api/privacy/export", params={"email": CUSTOMER})

    assert response.status_code == 200
    by_reference = {row[0]: row for row in _csv_rows(response.text)[1:]}
    # A formula-led name is neutralised; a plain phone number is left alone.
    assert by_reference["APT-0001"][3] == "'=1+1"
    assert by_reference["APT-0001"][5] == "+1 (555) 123-4567"
    assert by_reference["APT-0002"][6] == "'-cmd|/C calc"


# --------------------------------------------------------------------------- UC-007.AC4


@pytest.mark.req("UC-007.AC4")
def test_ac4_delete_anonymises_deletes_email_log_and_research_finds_nothing(applied_migrations):
    _seed_settings(applied_migrations)
    now = datetime.now(UTC)
    _insert_appointment(
        applied_migrations,
        "APT-0001",
        now - timedelta(days=2),
        name="Old Name",
        phone="07123456789",
        note="old note",
    )
    _insert_appointment(
        applied_migrations,
        "APT-0002",
        now - timedelta(days=1),
        status="Cancelled",
    )
    _insert_email_log(applied_migrations, CUSTOMER)
    _insert_email_log(applied_migrations, "Customer@Example.com")
    _insert_email_log(applied_migrations, OTHER)

    with _client(applied_migrations) as client:
        _login(client, applied_migrations)
        csrf = client.get("/ui/api/session").json()["csrfToken"]
        deleted = client.post(
            "/ui/api/privacy/delete",
            json={"email": CUSTOMER},
            headers={"X-CSRF-Token": csrf},
        )
        search_after = client.get("/ui/api/privacy/search", params={"email": CUSTOMER})

    assert deleted.status_code == 200
    assert deleted.json() == {
        "notice": (
            "Deleted the personal details on 2 appointments and 2 sent-email records "
            "for customer@example.com."
        )
    }
    # A new search finds nothing: the rows are anonymised, so they no longer match.
    assert search_after.json() == {
        "email": CUSTOMER,
        "count": 0,
        "appointments": [],
        "canDelete": True,
        "deleteBlockedReason": None,
    }
    first = _load_appointment(applied_migrations, "APT-0001")
    second = _load_appointment(applied_migrations, "APT-0002")
    for row in (first, second):
        assert row["customer_name"] == retention.REMOVED
        assert row["customer_email"] == retention.REMOVED
        assert row["customer_phone"] is None
        assert row["note"] is None
    with sa.create_engine(applied_migrations).connect() as conn:
        assert (
            conn.execute(
                sa.select(sa.func.count())
                .select_from(tables.email_log)
                .where(tables.email_log.c.recipient.ilike(CUSTOMER))
            ).scalar_one()
            == 0
        )
        assert (
            conn.execute(
                sa.select(sa.func.count())
                .select_from(tables.email_log)
                .where(tables.email_log.c.recipient == OTHER)
            ).scalar_one()
            == 1
        )


@pytest.mark.req("UC-007.AC4")
def test_ac4_delete_refused_during_upcoming_booked_and_nothing_changes(applied_migrations):
    _seed_settings(applied_migrations)
    now = datetime.now(UTC)
    _insert_appointment(applied_migrations, "APT-0001", now - timedelta(days=1), name="Past Name")
    _insert_appointment(
        applied_migrations,
        "APT-0002",
        now + timedelta(days=1),
        name="Upcoming Name",
        phone="07123456789",
        note="upcoming",
    )
    _insert_email_log(applied_migrations, CUSTOMER)

    with _client(applied_migrations) as client:
        _login(client, applied_migrations)
        csrf = client.get("/ui/api/session").json()["csrfToken"]
        response = client.post(
            "/ui/api/privacy/delete",
            json={"email": CUSTOMER},
            headers={"X-CSRF-Token": csrf},
        )

    assert response.status_code == 422
    assert response.json() == {"status": 422, "title": _DELETE_BLOCKED_MESSAGE}
    past = _load_appointment(applied_migrations, "APT-0001")
    upcoming = _load_appointment(applied_migrations, "APT-0002")
    assert past["customer_name"] == "Past Name"
    assert past["customer_email"] == CUSTOMER
    assert upcoming["customer_name"] == "Upcoming Name"
    assert upcoming["customer_phone"] == "07123456789"
    assert upcoming["note"] == "upcoming"
    assert _audit_rows(applied_migrations, "privacy_delete") == []


# --------------------------------------------------------------------------- UC-007.AC5


@pytest.mark.req("UC-007.AC5")
def test_ac5_search_export_delete_are_audited_without_the_customer_email(applied_migrations):
    _seed_settings(applied_migrations)
    now = datetime.now(UTC)
    _insert_appointment(applied_migrations, "APT-0001", now - timedelta(days=2))
    _insert_appointment(applied_migrations, "APT-0002", now - timedelta(days=1), status="Cancelled")

    with _client(applied_migrations) as client:
        _login(client, applied_migrations)
        csrf = client.get("/ui/api/session").json()["csrfToken"]
        searched = client.get("/ui/api/privacy/search", params={"email": CUSTOMER})
        exported = client.get("/ui/api/privacy/export", params={"email": CUSTOMER})
        deleted = client.post(
            "/ui/api/privacy/delete",
            json={"email": CUSTOMER},
            headers={"X-CSRF-Token": csrf},
        )

    assert searched.status_code == 200
    assert exported.status_code == 200
    assert deleted.status_code == 200

    for event_type in ("privacy_search", "privacy_export", "privacy_delete"):
        rows = _audit_rows(applied_migrations, event_type)
        assert len(rows) == 1
        row = rows[0]
        assert row["actor_email"] == OWNER
        assert row["occurred_at"] is not None
        assert row["detail"] == "2"

    # The customer's email — the very thing that was deleted — is never in the audit log.
    with sa.create_engine(applied_migrations).connect() as conn:
        every_value = [
            str(value)
            for audit_row in conn.execute(sa.select(tables.audit_log)).mappings()
            for value in audit_row.values()
        ]
    assert CUSTOMER not in every_value
    assert "customer@example.com" not in " ".join(every_value)
