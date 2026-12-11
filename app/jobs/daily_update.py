"""Daily-update scheduled job (UC-003, S-018, P7): ``run`` and the standalone entry point.

``run`` is the 07:00-local daily job. It counts the appointments created through the portal
during the previous local calendar day (cancelled as a separate subset — R-RULE-11), the
7-day average and today's scheduled count, and emails the summary to
``settings.owner_notification_email`` — still sending 0 on an empty day. The email travels
through the outbox (P-ADR-004) exactly as the booking confirmation does: one row is inserted
in a transaction, dispatched immediately with ``send_now`` in the same run, and retried
3 times (``max_attempts=4``, 60 s base) through :mod:`app.jobs.outbox` before failing to
``email_log``.

The run takes the job's advisory lock first (P7 "one run at a time"); when another process
holds it the run logs "skipped" and returns without sending. The operator-alert tail of
UC-003.AC3 is S-019's, so there is no ``job_runs`` record yet: a manual same-day re-run
re-sends, and the lock guards only concurrency.

``main`` registers ``EmailServiceSender`` under ``EMAIL_CHANNEL`` — wiring that today only
``app.main`` does — then calls ``run``, so ``python -m app.jobs.daily_update`` is a
standalone one-shot. Scheduling the actual 07:00 tick is a later story.
"""

import logging
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from app.config import Settings
from app.integrations.email_service import EMAIL_CHANNEL, EmailServiceSender
from app.jobs.outbox import register_sender, send_now
from app.mapping.email_service import to_daily_update_email
from app.observability import new_trace
from app.repository import db
from app.repository import outbox as outbox_repo
from app.repository.jobs import try_advisory_lock
from app.repository.outbox import RetryPolicy
from app.service.daily_update import summarize
from app.service.slot_list import get_settings

logger = logging.getLogger(__name__)

_JOB_NAME = "daily_update"

# AC3's send side: one immediate send plus three retries, 60 s base backoff (well within the
# 1-hour window) — ``max_attempts`` is the dispatcher's total attempt count before "failed".
_RETRY_FOUR = RetryPolicy(max_attempts=4)


@dataclass(frozen=True)
class DailyUpdateResult:
    """What one ``run`` did: whether it skipped, the four counts, and the outbox row id."""

    skipped: bool
    booked: int
    cancelled: int
    seven_day_average: float
    scheduled_today: int
    outbox_id: int | None


def _skipped() -> DailyUpdateResult:
    return DailyUpdateResult(
        skipped=True,
        booked=0,
        cancelled=0,
        seven_day_average=0.0,
        scheduled_today=0,
        outbox_id=None,
    )


def _date_label(period_start: datetime, timezone: str) -> str:
    """Render the previous local day as ``%A %-d %B`` in the business time zone."""
    return period_start.astimezone(ZoneInfo(timezone)).strftime("%A %-d %B")


def _run_locked(database_url: str, now: datetime) -> DailyUpdateResult:
    """The lock is held: count, map, queue through the outbox and dispatch the email."""
    # Raises SettingsNotFound when no settings row has been seeded (same as the booking route).
    settings = get_settings(database_url)

    summary = summarize(database_url, now, settings.business_timezone)
    email = to_daily_update_email(
        owner_email=settings.owner_notification_email,
        date_label=_date_label(summary.period_start, settings.business_timezone),
        booked=summary.booked,
        cancelled=summary.cancelled,
        seven_day_average=summary.seven_day_average,
        scheduled_today=summary.scheduled_today,
    )

    with db.transaction(database_url) as conn:
        outbox_id = outbox_repo.insert(
            conn,
            channel=EMAIL_CHANNEL,
            idempotency_key=f"daily-update:{summary.period_end.isoformat()}",
            payload={
                "type": "daily_update",
                "appointment_reference": None,
                "recipient": settings.owner_notification_email,
                "scheduled_time": now.astimezone(UTC).isoformat(),
                "email": asdict(email),
            },
            retry=_RETRY_FOUR,
            now=now,
        )

    # Dispatch immediately (best-effort; never raises), as the booking route does.
    send_now(database_url, now, [outbox_id])

    logger.info(
        "daily_update run: booked=%d cancelled=%d seven_day_average=%.1f scheduled_today=%d",
        summary.booked,
        summary.cancelled,
        summary.seven_day_average,
        summary.scheduled_today,
        extra={"layer": "jobs", "event": "job"},
    )

    return DailyUpdateResult(
        skipped=False,
        booked=summary.booked,
        cancelled=summary.cancelled,
        seven_day_average=summary.seven_day_average,
        scheduled_today=summary.scheduled_today,
        outbox_id=outbox_id,
    )


def run(database_url: str, now: datetime) -> DailyUpdateResult:
    """Run the daily update once (P7): take the lock, count, and email the summary.

    ``now`` is an aware UTC instant (the scheduler's tick; tests pass a fixed one). When
    another process already holds the job's advisory lock this run returns
    ``skipped=True`` without writing anything; an unseeded ``settings`` row raises
    ``SettingsNotFound``.
    """
    new_trace()
    with try_advisory_lock(database_url, _JOB_NAME) as acquired:
        if not acquired:
            logger.info(
                "daily_update skipped: already running",
                extra={"layer": "jobs", "event": "job"},
            )
            return _skipped()
        return _run_locked(database_url, now)


def main(argv: list[str] | None = None) -> int:
    """Standalone entry point: wire the email sender from config, then run once.

    ``argv`` is accepted for parity with the other ``main`` entry points; the job takes
    no arguments. Registering the sender here is what makes
    ``python -m app.jobs.daily_update`` work without ``app.main``'s composition root.
    """
    del argv  # no arguments yet

    settings = Settings()
    register_sender(
        EMAIL_CHANNEL,
        EmailServiceSender(
            api_key=settings.email_api_key.get_secret_value(),
            base_url=settings.email_api_base_url,
            database_url=settings.database_url,
        ),
    )
    run(settings.database_url, datetime.now(UTC))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
