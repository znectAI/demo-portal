"""Scheduler process (S4, issue-79) — Job, Scheduler.tick, REGISTERED_JOBS, the loop
and the entry point.

AC1 (P7): ``tick(now)`` runs each due job exactly once with that ``now`` and
reschedules it — every 60 s for the outbox drain, at the next business-local
occurrence for the daily jobs. AC2 (P7): a raising job is logged ``error`` under its
run's trace id while the remaining jobs still run. AC3 (X1 / NFR-7): each run starts
its own trace; the loop writes one heartbeat per iteration. AC4 (NFR-4 / P7):
``REGISTERED_JOBS`` names and schedules, computed in the business time zone and
compared in UTC (the DST boundary shifts the daily instant by one hour).
"""

import json
import logging
import re
from datetime import UTC, datetime, timedelta

import pytest
import sqlalchemy as sa

import app.jobs.scheduler as sched
from app.observability import JsonFormatter, current_trace_id, new_trace
from app.repository import tables
from app.service.busy_cache import BUSY_CACHE_TTL

URL = "postgresql+psycopg://postgres@localhost:5432/app_test"
NEW_YORK = "America/New_York"
NOW = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)

HEX32 = re.compile(r"^[0-9a-f]{32}$")
AMBIENT_TRACE = "0af7651916cd43dd8448eb211c80319c"  # pragma: allowlist secret

_SETTINGS_ROW = {
    "business_timezone": NEW_YORK,
    "slot_length_minutes": 30,
    "business_phone": "01234 567890",
    "business_address": "1 Main Street, New York",
    "owner_notification_email": "owner@example.com",
}


def _job(name, *, interval=None, daily_at=None):
    """A stub job recording its ``(database_url, now)`` calls."""
    calls = []

    def func(database_url, now):
        calls.append((database_url, now))

    return sched.Job(name, func, interval=interval, daily_at=daily_at), calls


def _seed_settings(url: str) -> None:
    with sa.create_engine(url).connect() as conn:
        with conn.begin():
            conn.execute(sa.delete(tables.settings))
            conn.execute(sa.insert(tables.settings).values(**_SETTINGS_ROW))


def _clear_settings(url: str) -> None:
    with sa.create_engine(url).connect() as conn:
        with conn.begin():
            conn.execute(sa.delete(tables.settings))


def _job_log_lines(text: str) -> list[dict]:
    """The JSON log records the job emitted (layer ``jobs``), ignoring anything else."""
    lines = []
    for raw in text.splitlines():
        raw = raw.strip()
        if not raw:
            continue
        try:
            record = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if record.get("layer") == "jobs":
            lines.append(record)
    return lines


# ----------------------------------------------------------------------------- AC1


@pytest.mark.req("P7")
def test_ac1_tick_runs_due_interval_job_once_with_now():
    job, calls = _job("outbox", interval=timedelta(seconds=60))
    scheduler = sched.Scheduler(URL, "UTC", jobs=[job], now=NOW)

    outcomes = scheduler.tick(NOW)

    assert [(o.name, o.ok) for o in outcomes] == [("outbox", True)]
    assert calls == [(URL, NOW)]
    # Not due again until ``now + 60 s``.
    assert scheduler.tick(NOW + timedelta(seconds=59)) == []
    assert calls == [(URL, NOW)]


@pytest.mark.req("P7")
def test_ac1_tick_reschedules_interval_to_now_plus_interval():
    job, calls = _job("outbox", interval=timedelta(seconds=60))
    scheduler = sched.Scheduler(URL, "UTC", jobs=[job], now=NOW)

    scheduler.tick(NOW)
    scheduler.tick(NOW + timedelta(seconds=60))

    assert calls == [(URL, NOW), (URL, NOW + timedelta(seconds=60))]


@pytest.mark.req("P7")
def test_ac1_tick_does_not_run_daily_job_before_daily_at():
    job, calls = _job("daily_update", daily_at="07:00")
    before = datetime(2026, 3, 7, 11, 0, tzinfo=UTC)  # 06:00 EST, before 07:00 local
    scheduler = sched.Scheduler(URL, NEW_YORK, jobs=[job], now=before)

    assert scheduler.tick(before) == []
    assert calls == []


# ----------------------------------------------------------------------------- AC2


def _boom(url, now):
    raise RuntimeError("the job blew up")


@pytest.mark.req("P7")
def test_ac2_tick_isolates_raising_job_and_continues():
    ok_calls = []

    def fine(url, now):
        ok_calls.append(now)

    jobs = [
        sched.Job("boom", _boom, interval=timedelta(seconds=60)),
        sched.Job("fine", fine, interval=timedelta(seconds=60)),
    ]
    scheduler = sched.Scheduler(URL, "UTC", jobs=jobs, now=NOW)

    outcomes = scheduler.tick(NOW)

    by_name = {o.name: o for o in outcomes}
    assert by_name["boom"].ok is False
    assert by_name["boom"].error is not None
    assert "the job blew up" in by_name["boom"].error
    assert by_name["fine"].ok is True
    assert ok_calls == [NOW]


@pytest.mark.req("P7")
@pytest.mark.req("X1")
def test_ac2_job_error_logged_with_trace_id(caplog):
    caplog.set_level(logging.ERROR)
    caplog.handler.setFormatter(JsonFormatter())
    new_trace(AMBIENT_TRACE)

    scheduler = sched.Scheduler(
        URL,
        "UTC",
        jobs=[sched.Job("boom", _boom, interval=timedelta(seconds=60))],
        now=NOW,
    )
    scheduler.tick(NOW)

    lines = _job_log_lines(caplog.text)
    assert len(lines) == 1
    line = lines[0]
    assert line["level"] == "error"
    assert line["event"] == "job_error"
    assert "boom" in line["message"]
    assert HEX32.fullmatch(line["trace_id"])
    assert line["trace_id"] != AMBIENT_TRACE


# ----------------------------------------------------------------------------- AC3


@pytest.mark.req("X1")
def test_ac3_tick_starts_a_fresh_trace_per_run():
    seen = []

    def record(url, now):
        seen.append(current_trace_id())

    jobs = [
        sched.Job("a", record, interval=timedelta(seconds=60)),
        sched.Job("b", record, interval=timedelta(seconds=60)),
    ]
    new_trace(AMBIENT_TRACE)
    scheduler = sched.Scheduler(URL, "UTC", jobs=jobs, now=NOW)

    scheduler.tick(NOW)

    assert len(seen) == 2
    for trace in seen:
        assert HEX32.fullmatch(trace)
        assert trace != AMBIENT_TRACE
    assert seen[0] != seen[1]


class _StopLoop(Exception):
    pass


@pytest.mark.req("X1")
@pytest.mark.req("NFR-7")
def test_ac3_run_forever_writes_one_heartbeat_per_loop(monkeypatch):
    recorded = []

    def heartbeat(database_url, now):
        recorded.append((database_url, now))
        raise _StopLoop()

    monkeypatch.setattr(sched, "write_heartbeat", heartbeat)

    job, calls = _job("outbox", interval=timedelta(seconds=60))
    scheduler = sched.Scheduler(URL, "UTC", jobs=[job], now=NOW)

    with pytest.raises(_StopLoop):
        scheduler.run_forever()

    assert len(recorded) == 1
    assert recorded[0][0] == URL
    assert isinstance(recorded[0][1], datetime)
    # tick ran the due job with the same ``now`` the heartbeat recorded.
    assert calls == recorded


# ----------------------------------------------------------------------------- AC4


@pytest.mark.req("NFR-4")
@pytest.mark.req("P7")
def test_ac4_registered_jobs_names_and_schedules():
    jobs = sched.REGISTERED_JOBS

    # S-016 appends ``event_status`` at a 5-minute interval so a deletion is seen within
    # the 15-minute window, S-015 appends ``busy_time`` at a 4-minute interval so the
    # free/busy cache is refreshed and affected appointments flagged (ADR-004), and S-017
    # appends ``reminder`` at a 1-minute interval so a reminder goes out within 2 minutes
    # of its due time (NFR-4).
    assert [j.name for j in jobs] == [
        "outbox",
        "daily_update",
        "retention",
        "event_status",
        "busy_time",
        "reminder",
    ]

    outbox, daily, retention, event_status, busy_time, reminder = jobs
    assert outbox.interval == timedelta(seconds=60)
    assert outbox.daily_at is None
    assert daily.interval is None
    assert daily.daily_at == "07:00"
    assert retention.interval is None
    assert retention.daily_at == "03:00"
    assert event_status.interval == timedelta(minutes=5)
    assert event_status.daily_at is None
    assert busy_time.interval == timedelta(minutes=4)
    assert busy_time.daily_at is None
    assert reminder.interval == timedelta(minutes=1)
    assert reminder.daily_at is None

    # Exactly one schedule per job.
    for job in jobs:
        assert (job.interval is None) != (job.daily_at is None)


@pytest.mark.req("ADR-004")
def test_busy_time_interval_plus_poll_delay_is_shorter_than_cache_ttl():
    # A 4-minute poll plus the scheduler's 5-second tick delay lands a fresh entry before
    # the previous one reaches the 5-minute freshness boundary (ADR-004).
    busy_time_job = next(job for job in sched.REGISTERED_JOBS if job.name == "busy_time")

    assert busy_time_job.interval == timedelta(minutes=4)
    assert busy_time_job.interval + timedelta(seconds=sched._POLL_SECONDS) < BUSY_CACHE_TTL


@pytest.mark.req("P7")
@pytest.mark.req("NFR-4")
def test_ac4_daily_occurrence_across_dst_boundary():
    job, calls = _job("daily_update", daily_at="07:00")
    before = datetime(2026, 3, 7, 11, 0, tzinfo=UTC)  # Saturday, 06:00 EST
    scheduler = sched.Scheduler(URL, NEW_YORK, jobs=[job], now=before)

    saturday_0700 = datetime(2026, 3, 7, 12, 0, tzinfo=UTC)  # 07:00 EST
    sunday_0700 = datetime(2026, 3, 8, 11, 0, tzinfo=UTC)  # 07:00 EDT (DST began)

    assert scheduler.tick(before) == []
    assert scheduler.tick(saturday_0700) == [sched.JobOutcome("daily_update", True)]
    # One hour before the Sunday occurrence is still not due.
    assert scheduler.tick(datetime(2026, 3, 8, 10, 59, tzinfo=UTC)) == []
    assert scheduler.tick(sunday_0700) == [sched.JobOutcome("daily_update", True)]

    assert calls == [(URL, saturday_0700), (URL, sunday_0700)]


# --------------------------------------------------------------------- entry point


@pytest.mark.req("P7")
def test_main_seeded_builds_and_runs_scheduler(applied_migrations, monkeypatch):
    _seed_settings(applied_migrations)
    monkeypatch.setenv("DATABASE_URL", applied_migrations)
    ran = {}

    def run_forever(self):
        ran["self"] = self
        return 0

    monkeypatch.setattr(sched.Scheduler, "run_forever", run_forever)

    exit_code = sched.main([])

    assert exit_code == 0
    assert isinstance(ran["self"], sched.Scheduler)


@pytest.mark.req("P7")
def test_main_returns_2_when_settings_row_missing(applied_migrations, monkeypatch, caplog):
    _clear_settings(applied_migrations)
    monkeypatch.setenv("DATABASE_URL", applied_migrations)
    caplog.set_level(logging.ERROR)

    exit_code = sched.main([])

    assert exit_code == 2
    assert any(record.levelno >= logging.ERROR for record in caplog.records)
    _seed_settings(applied_migrations)  # leave the shared DB seeded for other files
