"""Privacy-request repository reads/writes (S-023, S1).

Covers the repository interfaces the plan adds for UC-007:

- ``app.repository.appointments.load_by_email`` — case-insensitive, ordered by
  ``start_time`` then ``reference``, scoped to one email, and never matching the
  ``"[removed]"`` anonymised marker (so a search after delete finds nothing).
- ``app.repository.email_log.delete_by_recipient`` — deletes every email-log row to a
  recipient (case-insensitive) in the caller's transaction and returns the count.
- ``app.repository.retention.anonymise_appointments_in`` — the connection-taking form of
  ``anonymise_appointments``, applying exactly the 12-month rule's ``set_columns`` and
  idempotent guard.

DB-backed tests share ``applied_migrations`` and empty the appointments/email_log
tables per test so the global queries stay isolated.
"""

from datetime import UTC, datetime, timedelta

import pytest
import sqlalchemy as sa

from app.repository import retention, tables
from app.repository.appointments import load_by_email
from app.repository.email_log import delete_by_recipient
from app.repository.retention import anonymise_appointments_in


@pytest.fixture(autouse=True)
def _clean_privacy_repo_tables(applied_migrations):
    """Empty the tables these repository functions touch, per test."""
    with sa.create_engine(applied_migrations).connect() as conn:
        with conn.begin():
            conn.execute(sa.delete(tables.email_log))
            conn.execute(sa.delete(tables.appointments))
    yield


def _insert_appointment(
    url: str,
    reference: str,
    start_time: datetime,
    *,
    status: str = "Booked",
    name: str = "A. Customer",
    email: str = "customer@example.com",
    phone: str | None = None,
    note: str | None = None,
    reminder_choice: str = "15_min",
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
                    created_at=start_time - timedelta(days=1),
                    google_event_id=None,
                    google_sync_status="Pending",
                    flagged=False,
                )
            )


def _insert_email_log(
    url: str,
    recipient: str,
    scheduled_time: datetime | None = None,
) -> int:
    scheduled_time = scheduled_time or datetime(2026, 11, 1, 15, 0, tzinfo=UTC)
    with sa.create_engine(url).connect() as conn:
        with conn.begin():
            result = conn.execute(
                sa.insert(tables.email_log)
                .values(
                    appointment_reference=None,
                    type="confirmation",
                    recipient=recipient,
                    scheduled_time=scheduled_time,
                    sent_time=scheduled_time + timedelta(seconds=1),
                    status="Sent",
                    attempts=1,
                    trace_id=None,
                )
                .returning(tables.email_log.c.id)
            )
            return result.scalar_one()


def _anonymise_in(url: str, references: list[str]) -> int:
    with sa.create_engine(url).connect() as conn:
        with conn.begin():
            return anonymise_appointments_in(conn, references=references)


def _load_appointment(url: str, reference: str) -> dict:
    with sa.create_engine(url).connect() as conn:
        return dict(
            conn.execute(
                sa.select(tables.appointments).where(tables.appointments.c.reference == reference)
            )
            .mappings()
            .one()
        )


# ---------------------------------------------------------------------- load_by_email


@pytest.mark.req("UC-007.AC2")
def test_load_by_email_is_case_insensitive_ordered_and_scoped(applied_migrations):
    start = datetime(2026, 12, 1, 14, 0, tzinfo=UTC)
    # Two rows share a start to pin the reference tie-break; a mixed-case stored email
    # proves the match is case-insensitive; a different customer must be left out.
    _insert_appointment(applied_migrations, "APT-0002", start, status="Cancelled")
    _insert_appointment(
        applied_migrations, "APT-0001", start, status="Cancelled", email="Customer@Example.com"
    )
    _insert_appointment(applied_migrations, "APT-0003", start + timedelta(days=1))
    _insert_appointment(
        applied_migrations, "APT-0004", start - timedelta(days=1), email="other@example.com"
    )

    with sa.create_engine(applied_migrations).connect() as conn:
        rows = load_by_email(conn, "CUSTOMER@EXAMPLE.COM")

    assert [a.reference for a in rows] == ["APT-0001", "APT-0002", "APT-0003"]
    assert all(a.customer_email.lower() == "customer@example.com" for a in rows)
    assert {a.status.value for a in rows} == {"Cancelled", "Booked"}
    assert "APT-0004" not in [a.reference for a in rows]


@pytest.mark.req("UC-007.AC4")
def test_load_by_email_never_matches_anonymised_rows(applied_migrations):
    start = datetime(2026, 12, 1, 14, 0, tzinfo=UTC)
    _insert_appointment(applied_migrations, "APT-0001", start)
    # An already-anonymised row carries the fixed marker; it must never match a search.
    _insert_appointment(
        applied_migrations,
        "APT-0002",
        start + timedelta(days=1),
        name=retention.REMOVED,
        email=retention.REMOVED,
        phone=None,
        note=None,
    )

    with sa.create_engine(applied_migrations).connect() as conn:
        rows = load_by_email(conn, "customer@example.com")

    assert [a.reference for a in rows] == ["APT-0001"]


# ------------------------------------------------------------- delete_by_recipient


@pytest.mark.req("UC-007.AC4")
def test_delete_by_recipient_is_case_insensitive_and_returns_count(applied_migrations):
    _insert_email_log(applied_migrations, "customer@example.com")
    _insert_email_log(applied_migrations, "Customer@Example.com")
    _insert_email_log(applied_migrations, "customer@example.com")
    other_id = _insert_email_log(applied_migrations, "other@example.com")

    with sa.create_engine(applied_migrations).connect() as conn:
        with conn.begin():
            deleted = delete_by_recipient(conn, "CUSTOMER@EXAMPLE.COM")

    assert deleted == 3
    remaining = (
        sa.select(tables.email_log.c.id)
        .where(tables.email_log.c.recipient.ilike("customer@example.com"))
    )
    with sa.create_engine(applied_migrations).connect() as conn:
        ids = [row.id for row in conn.execute(remaining)]
        other_rows = conn.execute(
            sa.select(sa.func.count()).select_from(tables.email_log)
        ).scalar_one()

    assert ids == []
    assert other_rows == 1
    assert other_id in {
        row.id
        for row in (
            sa.create_engine(applied_migrations)
            .connect()
            .execute(sa.select(tables.email_log.c.id))
        )
    }


# -------------------------------------------------- anonymise_appointments_in


@pytest.mark.req("UC-007.AC4")
def test_anonymise_appointments_in_writes_the_12_month_columns(applied_migrations):
    start = datetime(2026, 12, 1, 14, 0, tzinfo=UTC)
    target = "APT-0001"
    other = "APT-0002"
    _insert_appointment(
        applied_migrations, target, start, name="Old Name", phone="07123456789", note="old note"
    )
    _insert_appointment(
        applied_migrations,
        other,
        start + timedelta(days=1),
        name="Keep Name",
        phone="07999999999",
        note="keep note",
    )

    anonymised = _anonymise_in(applied_migrations, [target])

    target_row = _load_appointment(applied_migrations, target)
    other_row = _load_appointment(applied_migrations, other)
    assert anonymised == 1
    assert target_row["customer_name"] == retention.REMOVED
    assert target_row["customer_email"] == retention.REMOVED
    assert target_row["customer_phone"] is None
    assert target_row["note"] is None
    # Reference, times and status survive (statistics, R-SRC-1).
    assert target_row["reference"] == target
    assert target_row["status"] == "Booked"
    assert target_row["start_time"] == start
    # The other customer's personal fields are untouched.
    assert other_row["customer_name"] == "Keep Name"
    assert other_row["customer_email"] == "customer@example.com"
    assert other_row["customer_phone"] == "07999999999"
    assert other_row["note"] == "keep note"


@pytest.mark.req("UC-007.AC4")
def test_anonymise_appointments_in_is_idempotent(applied_migrations):
    start = datetime(2026, 12, 1, 14, 0, tzinfo=UTC)
    _insert_appointment(
        applied_migrations,
        "APT-0001",
        start,
        name="Old Name",
        phone="07123456789",
        note="old note",
    )

    first = _anonymise_in(applied_migrations, ["APT-0001"])
    second = _anonymise_in(applied_migrations, ["APT-0001"])

    row = _load_appointment(applied_migrations, "APT-0001")
    assert first == 1
    assert second == 0
    assert row["customer_email"] == retention.REMOVED
    assert row["customer_name"] == retention.REMOVED
    assert row["customer_phone"] is None
    assert row["note"] is None