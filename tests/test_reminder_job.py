"""Reminder job (S-017, issue-55) — ``run`` end to end.

AC1–AC5 drive the whole job: seed ``appointments`` + ``settings``, register an
``EmailServiceSender`` on ``httpx.MockTransport`` (as ``test_daily_update.py`` does),
call ``reminder.run(database_url, due)`` and assert the captured POST and the
``email_log`` / ``reminder_status`` outcomes. The retry-then-failed and the
restart-mid-send edges (UC-002.AC5), the P7 advisory-lock skip, and the
unseeded-settings error are covered here too.
"""

import json
from datetime import datetime, timedelta

import httpx
import pytest
import sqlalchemy as sa

from app.integrations.email_service import EMAIL_CHANNEL, EmailServiceSender
from app.jobs import outbox as outbox_jobs
from app.jobs import reminder as reminder_job
from app.repository import tables
from app.repository.jobs import try_advisory_lock
from app.service.slot_list import SettingsNotFound
from app.service.times import local_to_utc

NEW_YORK = "America/New_York"
OWNER_EMAIL = "owner@example.com"

# Placeholder, not a credential: keep the literal out of a keyword-named field.
_AUTH_MATERIAL = "auth-material-value"
BASE_URL = "https://email.example.com"

_DEFAULT_SETTINGS = {
    "business_timezone": NEW_YORK,
    "slot_length_minutes": 30,
    "business_phone": "01234 567890",
    "business_address": "1 Main Street, New York",
    "owner_notification_email": OWNER_EMAIL,
}


@pytest.fixture(autouse=True)
def _clean(applied_migrations):
    with sa.create_engine(applied_migrations).connect() as conn:
        with conn.begin():
            conn.execute(sa.delete(tables.outbox))
            conn.execute(sa.delete(tables.email_log))
            conn.execute(sa.delete(tables.appointments))
            conn.execute(sa.delete(tables.settings))
            conn.execute(sa.insert(tables.settings).values(**_DEFAULT_SETTINGS))
    yield


def _local(day: int, hour: int, minute: int) -> datetime:
    """A business-local wall-clock instant, converted to the UTC the columns store."""
    return local_to_utc(datetime(2026, 12, day, hour, minute), NEW_YORK)


def _seed(
    url: str,
    reference: str,
    *,
    start_time: datetime,
    reminder_choice: str = "15_min",
    reminder_status: str = "Pending",
    status: str = "Booked",
    created_at: datetime | None = None,
) -> None:
    created_at = created_at if created_at is not None else start_time - timedelta(days=7)
    with sa.create_engine(url).connect() as conn:
        with conn.begin():
            conn.execute(
                sa.insert(tables.appointments).values(
                    reference=reference,
                    start_time=start_time,
                    end_time=start_time + timedelta(minutes=30),
                    status=status,
                    customer_name="A. Customer",
                    customer_email="customer@example.com",
                    customer_phone=None,
                    note=None,
                    reminder_choice=reminder_choice,
                    reminder_status=reminder_status,
                    created_at=created_at,
                    google_event_id=None,
                    google_sync_status="Pending",
                    flagged=False,
                )
            )


def _capturing_sender(url: str, captured: list) -> None:
    def handler(request):
        captured.append(request)
        return httpx.Response(200)

    outbox_jobs.register_sender(
        EMAIL_CHANNEL,
        EmailServiceSender(
            api_key=_AUTH_MATERIAL,
            base_url=BASE_URL,
            database_url=url,
            client=httpx.Client(transport=httpx.MockTransport(handler)),
        ),
    )


def _failing_sender(url: str) -> None:
    def handler(request):
        return httpx.Response(500)

    outbox_jobs.register_sender(
        EMAIL_CHANNEL,
        EmailServiceSender(
            api_key=_AUTH_MATERIAL,
            base_url=BASE_URL,
            database_url=url,
            client=httpx.Client(transport=httpx.MockTransport(handler)),
        ),
    )


def _outbox_rows(url: str, *, channel: str = "email") -> list[dict]:
    with sa.create_engine(url).connect() as conn:
        return [
            dict(row)
            for row in conn.execute(
                sa.select(tables.outbox).where(tables.outbox.c.channel == channel)
            ).mappings()
        ]


def _email_log_rows(url: str) -> list[dict]:
    with sa.create_engine(url).connect() as conn:
        return [dict(row) for row in conn.execute(sa.select(tables.email_log)).mappings()]


def _appointment(url: str, reference: str) -> dict:
    with sa.create_engine(url).connect() as conn:
        return dict(
            conn.execute(
                sa.select(tables.appointments).where(tables.appointments.c.reference == reference)
            )
            .mappings()
            .one()
        )


# ------------------------------------------------------------------------- UC-002.AC1


@pytest.mark.req("UC-002.AC1")
def test_ac1_default_reminder_sent_once_and_logged(applied_migrations):
    # A 10:00 appointment with the default 15-minute reminder: at 09:45 the job sends
    # exactly one email — by 09:47 the scheduler's next 1-minute tick would already have
    # fired it (the interval is asserted in tests/test_scheduler.py) — and logs it Sent.
    start = _local(14, 10, 0)
    due = _local(14, 9, 45)
    _seed(applied_migrations, "APT-0001", start_time=start, created_at=start - timedelta(days=2))
    captured = []
    _capturing_sender(applied_migrations, captured)

    result = reminder_job.run(applied_migrations, due)

    assert result.sent == 1
    assert result.skipped == 0
    assert result.failed == 0

    assert len(captured) == 1
    email = json.loads(captured[0].content)
    assert email["to"] == "customer@example.com"
    for body in (email["text_body"], email["html_body"]):
        assert "14 December" in body
        assert "10:00" in body
        assert _DEFAULT_SETTINGS["business_address"] in body
        assert _DEFAULT_SETTINGS["business_phone"] in body

    log_rows = _email_log_rows(applied_migrations)
    assert len(log_rows) == 1
    assert log_rows[0]["type"] == "reminder"
    assert log_rows[0]["status"] == "Sent"
    assert log_rows[0]["recipient"] == "customer@example.com"

    # The reminder_status gate flipped so a later tick can never double send.
    assert _appointment(applied_migrations, "APT-0001")["reminder_status"] == "Sent"

    outbox_rows = _outbox_rows(applied_migrations)
    assert len(outbox_rows) == 1
    assert outbox_rows[0]["status"] == "sent"
    assert outbox_rows[0]["idempotency_key"].startswith("reminder:")


# ------------------------------------------------------------------------- UC-002.AC2


@pytest.mark.req("UC-002.AC2")
def test_ac2_one_hour_and_24_hour_and_none(applied_migrations):
    # 1-hour -> due at start - 1h; 24-hour -> due at start - 24h; "none" -> never sent.
    _seed(applied_migrations, "APT-0001", start_time=_local(14, 15, 0), reminder_choice="1_hour")
    _seed(
        applied_migrations,
        "APT-0002",
        start_time=_local(15, 15, 0),
        reminder_choice="24_hours",
    )
    _seed(applied_migrations, "APT-0003", start_time=_local(14, 16, 0), reminder_choice="none")

    captured = []
    _capturing_sender(applied_migrations, captured)

    first = reminder_job.run(applied_migrations, _local(14, 14, 0))
    assert first.sent == 1
    assert first.skipped == 0
    assert first.failed == 0
    assert len(captured) == 1
    first_body = json.loads(captured[0].content)["text_body"]
    assert "14 December" in first_body  # the 1-hour appointment's start
    assert "15:00" in first_body

    second = reminder_job.run(applied_migrations, _local(14, 15, 0))
    assert second.sent == 1
    assert len(captured) == 2
    assert "15 December" in json.loads(captured[1].content)["text_body"]

    assert _appointment(applied_migrations, "APT-0001")["reminder_status"] == "Sent"
    assert _appointment(applied_migrations, "APT-0002")["reminder_status"] == "Sent"
    assert _appointment(applied_migrations, "APT-0003")["reminder_status"] == "Pending"

    # Nothing was queued or logged for the "no reminder" appointment.
    outbox_rows = _outbox_rows(applied_migrations)
    assert len(outbox_rows) == 2
    assert all("APT-0003" not in row["idempotency_key"] for row in outbox_rows)
    assert len(_email_log_rows(applied_migrations)) == 2


# ------------------------------------------------------------------------- UC-002.AC3


@pytest.mark.req("UC-002.AC3")
def test_ac3_past_at_booking_is_skipped(applied_migrations):
    # A 24-hour reminder booked only 3 hours before the start: its reminder time was
    # already past when it was saved, so nothing is sent and it is logged Skipped.
    start = _local(14, 15, 0)
    _seed(
        applied_migrations,
        "APT-0001",
        start_time=start,
        reminder_choice="24_hours",
        created_at=start - timedelta(hours=3),
    )
    captured = []
    _capturing_sender(applied_migrations, captured)

    result = reminder_job.run(applied_migrations, start - timedelta(hours=1))

    assert result.sent == 0
    assert result.skipped == 1
    assert result.failed == 0

    assert captured == []
    assert _outbox_rows(applied_migrations) == []

    log_rows = _email_log_rows(applied_migrations)
    assert len(log_rows) == 1
    assert log_rows[0]["type"] == "reminder"
    assert log_rows[0]["status"] == "Skipped"
    assert log_rows[0]["attempts"] == 0
    assert log_rows[0]["sent_time"] is None
    assert log_rows[0]["recipient"] == "customer@example.com"
    assert log_rows[0]["scheduled_time"] == start - timedelta(hours=24)

    assert _appointment(applied_migrations, "APT-0001")["reminder_status"] == "Skipped"


# ------------------------------------------------------------------------- UC-002.AC4


@pytest.mark.req("UC-002.AC4")
def test_ac4_cancelled_appointment_gets_no_reminder(applied_migrations):
    # The owner deleted the Google event, so the appointment is Cancelled (S-016): the
    # reminder job skips it by ``status`` even at its due time.
    _seed(applied_migrations, "APT-0001", start_time=_local(14, 10, 0), status="Cancelled")
    captured = []
    _capturing_sender(applied_migrations, captured)

    result = reminder_job.run(applied_migrations, _local(14, 9, 45))

    assert result.sent == 0
    assert result.skipped == 0
    assert result.failed == 0
    assert captured == []
    assert _outbox_rows(applied_migrations) == []
    assert _email_log_rows(applied_migrations) == []

    row = _appointment(applied_migrations, "APT-0001")
    assert row["status"] == "Cancelled"
    assert row["reminder_status"] == "Pending"


# ------------------------------------------------------------------------- UC-002.AC5


@pytest.mark.req("UC-002.AC5")
def test_ac5_retries_every_two_minutes_then_failed(applied_migrations):
    # Default 15-minute reminder: a failing email service keeps the row pending at a
    # flat 2-minute interval until the appointment start, then the budget runs out.
    start = _local(14, 10, 0)
    due = _local(14, 9, 45)
    _seed(applied_migrations, "APT-0001", start_time=start, created_at=start - timedelta(days=2))
    _failing_sender(applied_migrations)

    result = reminder_job.run(applied_migrations, due)
    assert result.sent == 1  # reminder_status flips to Sent on enqueue (at-most-once gate)

    # The immediate send already failed once and was rescheduled 2 minutes out.
    outbox_rows = _outbox_rows(applied_migrations)
    assert len(outbox_rows) == 1
    assert outbox_rows[0]["status"] == "pending"
    assert outbox_rows[0]["attempts"] == 1
    assert outbox_rows[0]["base_delay_seconds"] == 120
    assert outbox_rows[0]["cap_delay_seconds"] == 120
    assert outbox_rows[0]["max_attempts"] == 9  # ceil(15 min / 2 min) + 1

    # Retry every 2 minutes: still pending through every attempt before the start.
    for offset in range(120, 900, 120):  # 2..14 minutes after due, all before 10:00
        outbox_jobs.run(applied_migrations, due + timedelta(seconds=offset), limit=100)

    outbox_rows = _outbox_rows(applied_migrations)
    assert outbox_rows[0]["status"] == "pending"
    assert outbox_rows[0]["attempts"] == 8

    # The attempt at/after the start exhausts the budget and fails the row.
    outbox_jobs.run(applied_migrations, due + timedelta(seconds=960), limit=100)

    outbox_rows = _outbox_rows(applied_migrations)
    assert outbox_rows[0]["status"] == "failed"

    log_rows = _email_log_rows(applied_migrations)
    assert len(log_rows) == 1
    assert log_rows[0]["type"] == "reminder"
    assert log_rows[0]["status"] == "Failed"
    assert log_rows[0]["attempts"] == 9  # one immediate send + eight retries


@pytest.mark.req("UC-002.AC5")
def test_ac5_restart_mid_send_sends_at_most_one(applied_migrations):
    # After a first failing run, a scheduler restart (a second run 60 s later) must not
    # enqueue a second email: the reminder_status gate is already Sent.
    start = _local(14, 10, 0)
    due = _local(14, 9, 45)
    _seed(applied_migrations, "APT-0001", start_time=start, created_at=start - timedelta(days=2))
    _failing_sender(applied_migrations)

    reminder_job.run(applied_migrations, due)

    second = reminder_job.run(applied_migrations, due + timedelta(seconds=60))
    assert second.sent == 0
    assert second.skipped == 0
    assert second.failed == 0

    assert len(_outbox_rows(applied_migrations)) == 1
    log_rows = _email_log_rows(applied_migrations)
    assert len(log_rows) == 1
    assert log_rows[0]["status"] == "Failed"
    assert log_rows[0]["attempts"] == 1  # only the first immediate attempt
    assert _appointment(applied_migrations, "APT-0001")["reminder_status"] == "Sent"


# ------------------------------------------------------------------------- P7 lock / skip


@pytest.mark.req("P7")
def test_run_skips_when_lock_held(applied_migrations):
    _seed(applied_migrations, "APT-0001", start_time=_local(14, 10, 0))
    captured = []
    _capturing_sender(applied_migrations, captured)
    due = _local(14, 9, 45)

    with try_advisory_lock(applied_migrations, "reminder"):
        result = reminder_job.run(applied_migrations, due)

    assert result == reminder_job.ReminderRun()
    assert captured == []
    assert _outbox_rows(applied_migrations) == []

    # Once the lock is released the same run proceeds.
    result2 = reminder_job.run(applied_migrations, due)
    assert result2.sent == 1
    assert len(captured) == 1


# ------------------------------------------------------------------------- error flow


def test_run_raises_settings_not_found_when_unseeded(applied_migrations):
    with sa.create_engine(applied_migrations).connect() as conn:
        with conn.begin():
            conn.execute(sa.delete(tables.settings))

    with pytest.raises(SettingsNotFound):
        reminder_job.run(applied_migrations, _local(14, 9, 45))

    assert _outbox_rows(applied_migrations) == []
