"""Advisory-lock skip for the outbox drain and retention run (S3, issue-79).

Covers the P7 single-flight paths the scheduler relies on: while another connection
holds the job's advisory lock, ``outbox.run`` returns an all-zero ``OutboxRun`` and
``retention.run`` returns an all-zero ``RetentionRun``, each logging "skipped" and
doing no work. (``daily_update.run`` already takes its lock; see test_daily_update.)
"""

import logging
from datetime import UTC, datetime, timedelta

import pytest
import sqlalchemy as sa

from app.jobs import outbox as outbox_jobs
from app.jobs import retention as retention_jobs
from app.observability import JsonFormatter
from app.repository import tables
from app.repository.jobs import try_advisory_lock

NOW = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)


@pytest.fixture(autouse=True)
def _clean(applied_migrations):
    """Empty the tables the two jobs touch, so global queries stay isolated."""
    with sa.create_engine(applied_migrations).connect() as conn:
        with conn.begin():
            conn.execute(sa.delete(tables.outbox))
            conn.execute(sa.delete(tables.appointments))
            conn.execute(sa.delete(tables.email_log))
            conn.execute(sa.delete(tables.audit_log))
    yield


def _insert_due_outbox(url: str) -> None:
    """One pending outbox row due at ``NOW`` (the drain would send it if unlocked)."""
    with sa.create_engine(url).connect() as conn:
        with conn.begin():
            conn.execute(
                sa.insert(tables.outbox).values(
                    channel="email",
                    idempotency_key="skip-outbox",
                    status="pending",
                    trace_id="trace-skip-outbox",
                    attempts=0,
                    max_attempts=3,
                    base_delay_seconds=60,
                    cap_delay_seconds=1800,
                    payload={"type": "daily_update", "recipient": "owner@example.com"},
                    next_attempt_at=NOW,
                    created_at=NOW,
                    sent_at=None,
                    last_error=None,
                )
            )


def _insert_old_appointment(url: str, reference: str) -> None:
    """An appointment over 12 months old (the retention run would anonymise it)."""
    start = NOW - timedelta(days=366)
    with sa.create_engine(url).connect() as conn:
        with conn.begin():
            conn.execute(
                sa.insert(tables.appointments).values(
                    reference=reference,
                    start_time=start,
                    end_time=start + timedelta(minutes=30),
                    status="Booked",
                    customer_name="Old Name",
                    customer_email="old@example.com",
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


def _load_appointment(url: str, reference: str) -> dict:
    with sa.create_engine(url).connect() as conn:
        return dict(
            conn.execute(
                sa.select(tables.appointments).where(
                    tables.appointments.c.reference == reference
                )
            )
            .mappings()
            .one()
        )


def _load_outbox(url: str) -> dict:
    with sa.create_engine(url).connect() as conn:
        return dict(conn.execute(sa.select(tables.outbox)).mappings().one())


@pytest.mark.req("P7")
def test_ac2_outbox_run_skips_when_lock_held(applied_migrations, caplog):
    _insert_due_outbox(applied_migrations)
    caplog.set_level(logging.INFO)
    caplog.handler.setFormatter(JsonFormatter())

    with try_advisory_lock(applied_migrations, "outbox"):
        result = outbox_jobs.run(applied_migrations, NOW)

    assert result == outbox_jobs.OutboxRun()
    assert _load_outbox(applied_migrations)["status"] == "pending"
    assert "skipped" in caplog.text.lower()


@pytest.mark.req("P7")
def test_ac2_retention_run_skips_when_lock_held(applied_migrations, caplog):
    _insert_old_appointment(applied_migrations, "APT-SKIP-0001")
    caplog.set_level(logging.INFO)
    caplog.handler.setFormatter(JsonFormatter())

    with try_advisory_lock(applied_migrations, "retention"):
        result = retention_jobs.run(applied_migrations, NOW)

    assert result == retention_jobs.RetentionRun()
    # The over-12-month appointment is untouched: the rules never applied.
    assert _load_appointment(applied_migrations, "APT-SKIP-0001")["customer_name"] == "Old Name"
    assert "skipped" in caplog.text.lower()