"""Daily-update job (S4, issue-41) — ``run`` / ``main`` end to end.

AC1 and AC2 drive the whole job: seed ``appointments`` + ``settings``, register an
``EmailServiceSender`` on ``httpx.MockTransport`` (as ``test_booking_api.py`` does),
call ``daily_update.run(database_url, 07:00 local)`` and assert the one captured
POST and the ``email_log`` row show the right counts. The empty-day and
retry-then-failed edges (UC-003.AC3's send side), the P7 advisory-lock skip, the
unseeded-settings error, and the standalone ``python -m app.jobs.daily_update``
entry point are covered here too.
"""

import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest
import sqlalchemy as sa

from app.integrations.email_service import EMAIL_CHANNEL, EmailServiceSender
from app.jobs import daily_update as daily_job
from app.jobs import outbox as outbox_jobs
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


def _future_start(day: int) -> datetime:
    return datetime(2026, 12, day, 9, 0, tzinfo=UTC)


def _seed(
    url: str,
    reference: str,
    *,
    created_at: datetime,
    start_time: datetime,
    status: str = "Booked",
) -> None:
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
                    reminder_choice="15_min",
                    reminder_status="Pending",
                    created_at=created_at,
                    google_event_id=None,
                    google_sync_status="Pending",
                    flagged=False,
                )
            )


def _seed_summary_tree(url: str) -> None:
    """6 created yesterday (5 Booked + 1 Cancelled), a 14-row 7-day window, 1 today."""
    yesterday = [
        ("APT-0001", 9, "Booked", 21),
        ("APT-0002", 10, "Booked", 22),
        ("APT-0003", 11, "Booked", 23),
        ("APT-0004", 12, "Booked", 24),
        ("APT-0005", 13, "Booked", 25),
        ("APT-0006", 14, "Cancelled", 26),
    ]
    for reference, hour, status, start_day in yesterday:
        _seed(
            url,
            reference,
            created_at=local_to_utc(datetime(2026, 6, 8, hour, 0), NEW_YORK),
            start_time=_future_start(start_day),
            status=status,
        )

    history = [
        ("APT-0007", 2, 10, 10),
        ("APT-0008", 2, 11, 11),
        ("APT-0009", 3, 10, 12),
        ("APT-0010", 4, 10, 13),
        ("APT-0011", 5, 10, 14),
        ("APT-0012", 6, 10, 15),
        ("APT-0013", 7, 10, 16),
        ("APT-0014", 7, 11, 17),
    ]
    for reference, day, hour, start_day in history:
        _seed(
            url,
            reference,
            created_at=local_to_utc(datetime(2026, 6, day, hour, 0), NEW_YORK),
            start_time=_future_start(start_day),
        )

    _seed(
        url,
        "APT-0015",
        created_at=local_to_utc(datetime(2026, 6, 1, 10, 0), NEW_YORK),
        start_time=local_to_utc(datetime(2026, 6, 9, 15, 0), NEW_YORK),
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


def _today_at_0700() -> datetime:
    return local_to_utc(datetime(2026, 6, 9, 7, 0), NEW_YORK)


# --------------------------------------------------------------------------- UC-003.AC1


@pytest.mark.req("UC-003.AC1")
def test_ac1_one_email_shows_yesterday_counts(applied_migrations):
    _seed_summary_tree(applied_migrations)
    captured = []
    _capturing_sender(applied_migrations, captured)

    result = daily_job.run(applied_migrations, _today_at_0700())

    assert result.skipped is False
    assert result.booked == 6
    assert result.cancelled == 1
    assert result.seven_day_average == 2.0
    assert result.scheduled_today == 1
    assert result.outbox_id is not None

    # Exactly one email was dispatched.
    assert len(captured) == 1
    payload = json.loads(captured[0].content)
    assert payload["type"] == "daily_update"
    assert payload["recipient"] == OWNER_EMAIL
    assert payload["appointment_reference"] is None

    email = payload["email"]
    assert email["to"] == OWNER_EMAIL
    for body in (email["text_body"], email["html_body"]):
        assert "6" in body
        assert "1" in body
        assert "2.0" in body

    # email_log recorded one Sent row for the owner.
    log_rows = _email_log_rows(applied_migrations)
    assert len(log_rows) == 1
    assert log_rows[0]["type"] == "daily_update"
    assert log_rows[0]["recipient"] == OWNER_EMAIL
    assert log_rows[0]["status"] == "Sent"
    assert log_rows[0]["attempts"] == 1

    # The outbox row is sent under the per-period idempotency key.
    outbox_rows = _outbox_rows(applied_migrations)
    assert len(outbox_rows) == 1
    assert outbox_rows[0]["status"] == "sent"
    assert outbox_rows[0]["idempotency_key"].startswith("daily-update:")


# --------------------------------------------------------------------------- UC-003.AC2


@pytest.mark.req("UC-003.AC2")
def test_ac2_local_day_split_2359_monday_vs_0001_tuesday(applied_migrations):
    monday_2359 = local_to_utc(datetime(2026, 11, 30, 23, 59), NEW_YORK)
    tuesday_0001 = local_to_utc(datetime(2026, 12, 1, 0, 1), NEW_YORK)
    next_week = local_to_utc(datetime(2026, 12, 7, 9, 0), NEW_YORK)
    _seed(applied_migrations, "APT-0001", created_at=monday_2359, start_time=next_week)
    _seed(
        applied_migrations,
        "APT-0002",
        created_at=tuesday_0001,
        start_time=next_week + timedelta(days=1),
    )

    captured = []
    _capturing_sender(applied_migrations, captured)

    tuesday_now = local_to_utc(datetime(2026, 12, 1, 7, 0), NEW_YORK)
    tuesday = daily_job.run(applied_migrations, tuesday_now)
    assert tuesday.booked == 1  # only the Monday 23:59 booking

    wednesday_now = local_to_utc(datetime(2026, 12, 2, 7, 0), NEW_YORK)
    wednesday = daily_job.run(applied_migrations, wednesday_now)
    assert wednesday.booked == 1  # only the Tuesday 00:01 booking

    assert len(captured) == 2


# --------------------------------------------------------------------------- UC-003.AC3 (send side)


@pytest.mark.req("UC-003.AC3")
def test_empty_day_still_sends_email_with_zeroes(applied_migrations):
    captured = []
    _capturing_sender(applied_migrations, captured)

    result = daily_job.run(applied_migrations, _today_at_0700())

    assert result.skipped is False
    assert result.booked == 0
    assert result.cancelled == 0
    assert result.seven_day_average == 0.0
    assert result.scheduled_today == 0

    assert len(captured) == 1
    email = json.loads(captured[0].content)["email"]
    assert "0" in email["text_body"]
    assert "0" in email["html_body"]


@pytest.mark.req("UC-003.AC3")
def test_retries_three_times_then_failed(applied_migrations):
    now = _today_at_0700()
    _seed(
        applied_migrations,
        "APT-0001",
        created_at=local_to_utc(datetime(2026, 6, 8, 10, 0), NEW_YORK),
        start_time=_future_start(1),
    )
    _failing_sender(applied_migrations)

    result = daily_job.run(applied_migrations, now)
    assert result.outbox_id is not None

    # One immediate send already failed; three drains retry at the backoff schedule
    # (60 s base): 60 s, +120 s, +240 s — all well within the 1-hour window.
    outbox_jobs.run(applied_migrations, now + timedelta(seconds=60), limit=100)
    outbox_jobs.run(applied_migrations, now + timedelta(seconds=180), limit=100)
    outbox_jobs.run(applied_migrations, now + timedelta(seconds=420), limit=100)

    outbox_rows = _outbox_rows(applied_migrations)
    assert len(outbox_rows) == 1
    assert outbox_rows[0]["status"] == "failed"
    assert outbox_rows[0]["max_attempts"] == 4  # one send + three retries

    log_rows = _email_log_rows(applied_migrations)
    assert len(log_rows) == 1
    assert log_rows[0]["type"] == "daily_update"
    assert log_rows[0]["status"] == "Failed"
    assert log_rows[0]["attempts"] == 4


# --------------------------------------------------------------------------- P7 lock / skip


@pytest.mark.req("P7")
def test_run_skips_when_lock_held_elsewhere(applied_migrations):
    _seed(
        applied_migrations,
        "APT-0001",
        created_at=local_to_utc(datetime(2026, 6, 8, 10, 0), NEW_YORK),
        start_time=_future_start(1),
    )
    captured = []
    _capturing_sender(applied_migrations, captured)
    now = _today_at_0700()

    with try_advisory_lock(applied_migrations, "daily_update"):
        result = daily_job.run(applied_migrations, now)

    assert result.skipped is True
    assert result.outbox_id is None
    assert captured == []
    assert _outbox_rows(applied_migrations) == []

    # Once the lock is released the same day's run proceeds.
    result2 = daily_job.run(applied_migrations, now)
    assert result2.skipped is False
    assert result2.booked == 1
    assert result2.outbox_id is not None
    assert len(captured) == 1


# --------------------------------------------------------------------------- error flow


def test_run_raises_settings_not_found_when_unseeded(applied_migrations):
    with sa.create_engine(applied_migrations).connect() as conn:
        with conn.begin():
            conn.execute(sa.delete(tables.settings))

    with pytest.raises(SettingsNotFound):
        daily_job.run(applied_migrations, _today_at_0700())

    assert _outbox_rows(applied_migrations) == []


# --------------------------------------------------------------------------- standalone entry


def test_main_runs_standalone(applied_migrations, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", applied_migrations)
    _seed(
        applied_migrations,
        "APT-0001",
        created_at=local_to_utc(datetime(2026, 6, 8, 10, 0), NEW_YORK),
        start_time=_future_start(1),
    )

    exit_code = daily_job.main([])

    assert exit_code == 0
    outbox_rows = _outbox_rows(applied_migrations)
    assert len(outbox_rows) == 1
    assert outbox_rows[0]["idempotency_key"].startswith("daily-update:")
