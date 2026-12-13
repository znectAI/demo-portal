"""The scheduler process (S-027, S4): ``tick``, the loop and the entry point.

One lightweight process — ``python -m app.jobs.scheduler`` — runs every registered job on
its schedule. A job is a name plus either an ``interval`` (the outbox drain, every 60 s) or
a ``daily_at`` business-local wall-clock time (the daily update at 07:00 and the retention
run at 03:00). ``tick`` runs each due job exactly once with that ``now``, each under its own
trace (X1), isolating a raising job so one failure never stops the others (P7), then
reschedules it. ``run_forever`` loops ``tick`` against real time, writing one
``scheduler_heartbeat`` beat per loop so ``/health/ready`` reports the scheduler's last beat
(X1 / NFR-7). Daily instants are computed in the seeded business time zone and compared in
UTC, so a DST boundary shifts them by the zone's real offset (NFR-4).

The job functions take their own P7 advisory locks; a busy lock makes them log "skipped" and
return all-zero results. There is no APScheduler/cron dependency and no ``job_runs`` record
yet (that is a later story): the per-process in-memory next-due state is the only schedule
record, so a restart may re-run an already-run daily job (daily update's stable idempotency
key limits the blast radius).
"""

import logging
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from app.config import Settings
from app.jobs import busy_time, daily_update, event_status, outbox, reminder, retention
from app.jobs.wiring import register_senders
from app.observability import new_trace
from app.repository.jobs import write_heartbeat
from app.service.slot_list import SettingsNotFound, get_settings
from app.service.times import local_to_utc

logger = logging.getLogger(__name__)

# The poll between ticks: a scheduling detail, not a spec value.
_POLL_SECONDS = 5


@dataclass(frozen=True)
class Job:
    """One scheduled job: a name plus exactly one of ``interval`` or ``daily_at``.

    ``func`` takes ``(database_url, now)`` and is invoked with the tick's ``now``.
    """

    name: str
    func: Callable[[str, datetime], Any]
    interval: timedelta | None = None
    daily_at: str | None = None

    def __post_init__(self) -> None:
        if (self.interval is None) == (self.daily_at is None):
            raise ValueError("a job must set exactly one of interval or daily_at")


@dataclass(frozen=True)
class JobOutcome:
    """What one job run did: its name, whether it succeeded, and any error message."""

    name: str
    ok: bool
    error: str | None = None


REGISTERED_JOBS: tuple[Job, ...] = (
    Job("outbox", outbox.run, interval=timedelta(seconds=60)),
    Job("daily_update", daily_update.run, daily_at="07:00"),
    Job("retention", retention.run, daily_at="03:00"),
    Job("event_status", event_status.run, interval=timedelta(minutes=5)),
    Job("busy_time", busy_time.run, interval=timedelta(minutes=4)),
    Job("reminder", reminder.run, interval=timedelta(minutes=1)),
)


def _next_daily_occurrence(
    after: datetime, daily_at: str, timezone: str, *, include_equal: bool
) -> datetime:
    """Return the next ``daily_at`` business-local occurrence as a UTC instant.

    ``include_equal=True`` returns ``daily_at`` itself when ``after`` is already that
    instant (the initial next-due); ``include_equal=False`` returns the first occurrence
    strictly after ``after`` (the reschedule). The wall-clock comparison is done in the
    business zone and the naive local wall clock is mapped back to UTC through
    :func:`app.service.times.local_to_utc`, so a DST boundary shifts the instant by the
    zone's real offset instead of a fixed one.
    """
    hour, minute = (int(part) for part in daily_at.split(":"))
    local = after.astimezone(ZoneInfo(timezone)).replace(tzinfo=None)
    occurrence = datetime(local.year, local.month, local.day, hour, minute)
    if occurrence < local or (not include_equal and occurrence == local):
        occurrence += timedelta(days=1)
    return local_to_utc(occurrence, timezone)


class Scheduler:
    """Track each job's next-due instant and run the due ones on ``tick``.

    Daily instants are computed in ``timezone`` (the seeded business time zone) and held
    as UTC, so ``tick`` compares against the UTC ``now`` it is given.
    """

    def __init__(
        self,
        database_url: str,
        timezone: str,
        jobs: Sequence[Job] = REGISTERED_JOBS,
        *,
        now: datetime,
    ) -> None:
        self.database_url = database_url
        self.timezone = timezone
        self._jobs = list(jobs)
        self._next_due: dict[str, datetime] = {
            job.name: self._initial_next_due(job, now) for job in self._jobs
        }

    def _initial_next_due(self, job: Job, now: datetime) -> datetime:
        if job.interval is not None:
            return now
        assert job.daily_at is not None  # guaranteed by Job.__post_init__
        return _next_daily_occurrence(now, job.daily_at, self.timezone, include_equal=True)

    def _reschedule(self, job: Job, now: datetime) -> datetime:
        if job.interval is not None:
            return now + job.interval
        assert job.daily_at is not None  # guaranteed by Job.__post_init__
        return _next_daily_occurrence(now, job.daily_at, self.timezone, include_equal=False)

    def _run_job(self, job: Job, now: datetime) -> JobOutcome:
        # X1 / NFR-7: every run starts its own trace, so a raising job logs under it.
        new_trace()
        try:
            job.func(self.database_url, now)
        except Exception as exc:  # noqa: BLE001 - a failing job must not stop the tick
            logger.error(
                "job %s raised: %s",
                job.name,
                exc,
                exc_info=True,
                extra={"layer": "jobs", "event": "job_error", "job": job.name},
            )
            return JobOutcome(job.name, ok=False, error=str(exc))
        return JobOutcome(job.name, ok=True)

    def tick(self, now: datetime) -> list[JobOutcome]:
        """Run each job whose next-due instant is ``<= now``, once, then reschedule it."""
        outcomes: list[JobOutcome] = []
        for job in self._jobs:
            if self._next_due[job.name] <= now:
                outcomes.append(self._run_job(job, now))
                self._next_due[job.name] = self._reschedule(job, now)
        return outcomes

    def run_forever(self) -> None:
        """Loop ``tick`` against real time, writing one heartbeat beat per loop (X1)."""
        while True:
            now = datetime.now(UTC)
            try:
                self.tick(now)
            finally:
                write_heartbeat(self.database_url, now)
            time.sleep(_POLL_SECONDS)


def main(argv: list[str] | None = None) -> int:
    """Entry point: wire the email sender, then run the scheduler loop forever.

    The scheduler reads the seeded ``settings`` row for the business time zone (the same
    precondition the daily update has); a missing row logs ``error`` and exits 2.
    """
    del argv  # no arguments yet

    settings = Settings()
    register_senders(settings)

    try:
        timezone = get_settings(settings.database_url).business_timezone
    except SettingsNotFound:
        logger.error(
            "scheduler cannot start: no settings row has been seeded",
            extra={"layer": "jobs", "event": "job_error"},
        )
        return 2

    scheduler = Scheduler(settings.database_url, timezone, now=datetime.now(UTC))
    scheduler.run_forever()
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
