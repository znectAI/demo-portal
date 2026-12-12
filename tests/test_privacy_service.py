"""Privacy service (S-023, S2): search, export and delete.

Covers ``app.service.privacy`` against the plan's interface: ``search`` returns a
``PrivacySearch`` (the matching appointments, ``can_delete`` and, when an upcoming Booked
appointment blocks deletion, the fixed reason); ``export_appointments`` lists only that
email's appointments regardless of status; ``delete`` anonymises the appointments, deletes
the email-log rows and audits the action in one transaction, or raises ``DeleteBlocked``
without writing anything when an upcoming Booked appointment remains.

DB-backed tests share ``applied_migrations`` and empty appointments/email_log/audit_log
per test. The service's own SQLAlchemy-free guarantee is exercised implicitly — these
tests call the service functions directly, not the repository.
"""

from datetime import UTC, datetime, timedelta

import pytest
import sqlalchemy as sa
from app.service.privacy import (
    DeleteBlocked,
    DeleteResult,
    PrivacySearch,
    delete,
    export_appointments,
    search,
)

from app.canonical import AppointmentStatus
from app.repository import retention, tables

OWNER = "owner@example.com"
EMAIL = "customer@example.com"
NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)

_DELETE_BLOCKED_MESSAGE = (
    "This customer has an upcoming appointment. Cancel it in Google Calendar first, then delete."
)


@pytest.fixture(autouse=True)
def _clean_privacy_service_tables(applied_migrations):
    with sa.create_engine(applied_migrations).connect() as conn:
        with conn.begin():
            conn.execute(sa.delete(tables.email_log))
            conn.execute(sa.delete(tables.audit_log))
            conn.execute(sa.delete(tables.appointments))
    yield


def _insert_appointment(
    url: str,
    reference: str,
    start_time: datetime,
    *,
    status: str = "Booked",
    email: str = EMAIL,
    name: str = "A. Customer",
    phone: str | None = None,
    note: str | None = None,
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
                    reminder_choice="15_min",
                    reminder_status="Pending",
                    created_at=start_time - timedelta(days=1),
                    google_event_id=None,
                    google_sync_status="Pending",
                    flagged=False,
                )
            )


def _insert_email_log(url: str, recipient: str) -> int:
    with sa.create_engine(url).connect() as conn:
        with conn.begin():
            result = conn.execute(
                sa.insert(tables.email_log)
                .values(
                    appointment_reference=None,
                    type="confirmation",
                    recipient=recipient,
                    scheduled_time=NOW,
                    sent_time=NOW + timedelta(seconds=1),
                    status="Sent",
                    attempts=1,
                    trace_id=None,
                )
                .returning(tables.email_log.c.id)
            )
            return result.scalar_one()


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


# -------------------------------------------------------------------------- search


@pytest.mark.req("UC-007.AC2")
def test_search_lists_only_that_email_and_flags_upcoming(applied_migrations):
    _insert_appointment(applied_migrations, "APT-0001", NOW - timedelta(days=1))
    _insert_appointment(applied_migrations, "APT-0002", NOW + timedelta(days=1))
    _insert_appointment(
        applied_migrations, "APT-0003", NOW + timedelta(days=2), status="Cancelled"
    )
    _insert_appointment(
        applied_migrations, "APT-0004", NOW + timedelta(days=3), email="other@example.com"
    )

    result = search(applied_migrations, "CUSTOMER@EXAMPLE.COM", OWNER, NOW)

    assert isinstance(result, PrivacySearch)
    assert [a.reference for a in result.appointments] == ["APT-0001", "APT-0002", "APT-0003"]
    assert all(a.customer_email.lower() == EMAIL for a in result.appointments)
    # APT-0001 is past, APT-0003 cancelled; only APT-0002 is an upcoming Booked row.
    assert result.can_delete is False
    assert result.delete_blocked_reason == _DELETE_BLOCKED_MESSAGE


@pytest.mark.req("UC-007.AC2")
def test_search_with_no_match_returns_empty_and_can_delete(applied_migrations):
    _insert_appointment(applied_migrations, "APT-0001", NOW + timedelta(days=1))

    result = search(applied_migrations, "nobody@example.com", OWNER, NOW)

    assert result.appointments == []
    assert result.can_delete is True
    assert result.delete_blocked_reason is None


@pytest.mark.req("UC-007.AC5")
def test_search_audits_privacy_search_with_the_count(applied_migrations):
    _insert_appointment(applied_migrations, "APT-0001", NOW - timedelta(days=2))
    _insert_appointment(applied_migrations, "APT-0002", NOW - timedelta(days=1))

    search(applied_migrations, EMAIL, OWNER, NOW)

    rows = _audit_rows(applied_migrations, "privacy_search")
    assert len(rows) == 1
    assert rows[0]["actor_email"] == OWNER
    assert rows[0]["detail"] == "2"
    assert rows[0]["occurred_at"] is not None


# ---------------------------------------------------------------- export_appointments


@pytest.mark.req("UC-007.AC3")
def test_export_lists_only_that_email_any_status(applied_migrations):
    _insert_appointment(applied_migrations, "APT-0001", NOW - timedelta(days=1))
    _insert_appointment(applied_migrations, "APT-0002", NOW + timedelta(days=1))
    _insert_appointment(
        applied_migrations, "APT-0003", NOW + timedelta(days=2), status="Cancelled"
    )
    _insert_appointment(
        applied_migrations, "APT-0004", NOW + timedelta(days=3), email="other@example.com"
    )

    result = export_appointments(applied_migrations, EMAIL, OWNER)

    assert [a.reference for a in result] == ["APT-0001", "APT-0002", "APT-0003"]
    assert all(a.customer_email == EMAIL for a in result)
    assert {a.status for a in result} == {
        AppointmentStatus.BOOKED,
        AppointmentStatus.CANCELLED,
    }


@pytest.mark.req("UC-007.AC5")
def test_export_audits_privacy_export_with_the_count(applied_migrations):
    _insert_appointment(applied_migrations, "APT-0001", NOW - timedelta(days=2))
    _insert_appointment(applied_migrations, "APT-0002", NOW - timedelta(days=1))

    export_appointments(applied_migrations, EMAIL, OWNER)

    rows = _audit_rows(applied_migrations, "privacy_export")
    assert len(rows) == 1
    assert rows[0]["actor_email"] == OWNER
    assert rows[0]["detail"] == "2"
    assert rows[0]["occurred_at"] is not None


# --------------------------------------------------------------------------- delete


@pytest.mark.req("UC-007.AC4")
def test_delete_anonymises_deletes_email_log_and_audits(applied_migrations):
    _insert_appointment(
        applied_migrations,
        "APT-0001",
        NOW - timedelta(days=3),
        name="Old Name",
        phone="07123456789",
        note="old note",
    )
    _insert_appointment(
        applied_migrations, "APT-0002", NOW - timedelta(days=2), status="Cancelled"
    )
    _insert_appointment(
        applied_migrations,
        "APT-0003",
        NOW - timedelta(days=1),
        email="other@example.com",
        name="Other Name",
    )
    _insert_email_log(applied_migrations, EMAIL)
    _insert_email_log(applied_migrations, "Customer@Example.com")
    other_log_id = _insert_email_log(applied_migrations, "other@example.com")

    result = delete(applied_migrations, "CUSTOMER@EXAMPLE.COM", OWNER, NOW)

    assert result == DeleteResult(anonymised_count=2, email_log_deleted=2)
    first = _load_appointment(applied_migrations, "APT-0001")
    second = _load_appointment(applied_migrations, "APT-0002")
    other = _load_appointment(applied_migrations, "APT-0003")
    for row in (first, second):
        assert row["customer_name"] == retention.REMOVED
        assert row["customer_email"] == retention.REMOVED
        assert row["customer_phone"] is None
        assert row["note"] is None
    # The other customer's appointment is untouched.
    assert other["customer_name"] == "Other Name"
    assert other["customer_email"] == "other@example.com"

    with sa.create_engine(applied_migrations).connect() as conn:
        assert conn.execute(
            sa.select(sa.func.count())
            .select_from(tables.email_log)
            .where(tables.email_log.c.recipient.ilike(EMAIL))
        ).scalar_one() == 0
        assert (
            conn.execute(
                sa.select(sa.func.count())
                .select_from(tables.email_log)
                .where(tables.email_log.c.id == other_log_id)
            ).scalar_one()
            == 1
        )

    rows = _audit_rows(applied_migrations, "privacy_delete")
    assert len(rows) == 1
    assert rows[0]["actor_email"] == OWNER
    assert rows[0]["detail"] == "2"


@pytest.mark.req("UC-007.AC4")
def test_delete_blocked_by_upcoming_booked_writes_nothing(applied_migrations):
    _insert_appointment(
        applied_migrations, "APT-0001", NOW - timedelta(days=1), name="Past Name"
    )
    _insert_appointment(
        applied_migrations, "APT-0002", NOW + timedelta(days=1), name="Upcoming Name"
    )
    log_id = _insert_email_log(applied_migrations, EMAIL)

    with pytest.raises(DeleteBlocked) as excinfo:
        delete(applied_migrations, EMAIL, OWNER, NOW)

    assert str(excinfo.value) == _DELETE_BLOCKED_MESSAGE
    # Nothing changed: appointments keep their personal data, email-log rows remain, and
    # no privacy_delete audit row is written (the whole action was refused).
    past = _load_appointment(applied_migrations, "APT-0001")
    upcoming = _load_appointment(applied_migrations, "APT-0002")
    assert past["customer_name"] == "Past Name"
    assert past["customer_email"] == EMAIL
    assert upcoming["customer_name"] == "Upcoming Name"
    assert upcoming["customer_email"] == EMAIL
    with sa.create_engine(applied_migrations).connect() as conn:
        assert (
            conn.execute(
                sa.select(sa.func.count())
                .select_from(tables.email_log)
                .where(tables.email_log.c.id == log_id)
            ).scalar_one()
            == 1
        )
    assert _audit_rows(applied_migrations, "privacy_delete") == []