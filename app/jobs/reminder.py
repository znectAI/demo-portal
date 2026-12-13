"""Reminder scheduled job (S-017, UC-002, P7): ``run`` and the standalone entry point.

The scheduler calls ``run`` every minute. Each run claims the due reminders atomically
(``claim_due_reminders``'s ``FOR UPDATE SKIP LOCKED``), then per reminder either records a
``Skipped`` email-log row when the reminder time was already past at booking (UC-002.AC3),
or enqueues one reminder email through the outbox and flips ``reminder_status`` to ``Sent``
in the same transaction — the at-most-once gate that makes a scheduler restart never double
send (UC-002.AC5). Emails travel through the outbox (P-ADR-004) exactly as the confirmation
does: one row is inserted in the transaction, dispatched immediately with ``send_now`` then
retried every 2 minutes until the appointment start (``max_attempts`` derived from the
remaining window) before failing to ``email_log``. A Cancelled appointment never reaches the
claim (it is filtered on ``status``), and reminders whose slot already started are flipped to
``Failed`` by ``fail_expired_reminders``.

``run`` takes the job's advisory lock first (P7 "one run at a time"); when another process
holds it the run logs "skipped" and returns an all-zero ``ReminderRun``. ``main`` wires the
outbox senders through ``register_senders`` (the same shared composition ``app.main`` uses)
then calls ``run``, so ``python -m app.jobs.reminder`` is a standalone one-shot.
"""

import logging
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from math import ceil

from app.canonical.enums import EmailLogType, ReminderStatus
from app.config import Settings
from app.integrations.email_service import EMAIL_CHANNEL
from app.jobs.outbox import send_now
from app.jobs.wiring import register_senders
from app.mapping.email_service import to_reminder_email
from app.observability import current_trace_id, new_trace
from app.repository import db
from app.repository import email_log as email_log_repo
from app.repository import outbox as outbox_repo
from app.repository.appointments import (
    claim_due_reminders,
    fail_expired_reminders,
    mark_reminder_status,
)
from app.repository.jobs import try_advisory_lock
from app.repository.outbox import RetryPolicy
from app.service.slot_list import get_settings

logger = logging.getLogger(__name__)

_JOB_NAME = "reminder"

# UC-002.AC5: a flat 2-minute retry interval (base == cap) whose budget runs out at/after
# the appointment start, so the outbox marks the row ``failed`` exactly then.
_RETRY_SECONDS = 120

# How many due reminders one run claims before dispatching (the claim is bounded per tick).
_CLAIM_LIMIT = 100


@dataclass(frozen=True)
class ReminderRun:
    """What one ``run`` did: reminders sent, skipped (past at booking) and failed (expired)."""

    sent: int = 0
    skipped: int = 0
    failed: int = 0


def _retry_policy(start_time: datetime, now: datetime) -> RetryPolicy:
    """The flat 2-minute retry policy whose budget runs out at/after the appointment start.

    ``max_attempts = max(1, ceil((start - now)/120) + 1)`` counts the immediate attempt plus
    one retry every 2 minutes up to the start, so the final failure happens at/after ``start``.
    """
    budget_seconds = max(0, (start_time - now).total_seconds())
    max_attempts = max(1, ceil(budget_seconds / _RETRY_SECONDS) + 1)
    return RetryPolicy(
        max_attempts=max_attempts,
        base_delay_seconds=_RETRY_SECONDS,
        cap_delay_seconds=_RETRY_SECONDS,
    )


def _run_locked(database_url: str, now: datetime) -> ReminderRun:
    """The lock is held: claim due reminders, then skip/send each and fail expired rows.

    Raises ``SettingsNotFound`` when no settings row has been seeded (same as the booking
    route and the daily update).
    """
    settings = get_settings(database_url)

    sent = 0
    skipped = 0
    outbox_ids: list[int] = []

    with db.transaction(database_url) as conn:
        for appointment in claim_due_reminders(conn, now, limit=_CLAIM_LIMIT):
            due_time = appointment.reminder_due_time
            assert due_time is not None  # claim filters reminder_choice != "none"

            if due_time < appointment.created_at:
                # UC-002.AC3: the reminder time was already past when it was booked.
                mark_reminder_status(conn, appointment.reference, ReminderStatus.SKIPPED)
                email_log_repo.record_skipped(
                    conn,
                    type=EmailLogType.REMINDER,
                    appointment_reference=appointment.reference,
                    recipient=appointment.customer_email,
                    scheduled_time=due_time,
                    trace_id=current_trace_id(),
                    now=now,
                )
                skipped += 1
                continue

            email = to_reminder_email(
                appointment=appointment,
                timezone=settings.business_timezone,
                business_phone=settings.business_phone,
                business_address=settings.business_address,
            )
            outbox_id = outbox_repo.insert(
                conn,
                channel=EMAIL_CHANNEL,
                idempotency_key=f"reminder:{appointment.reference}",
                payload={
                    "type": EmailLogType.REMINDER.value,
                    "appointment_reference": appointment.reference,
                    "recipient": appointment.customer_email,
                    "scheduled_time": due_time.astimezone(UTC).isoformat(),
                    "email": asdict(email),
                },
                retry=_retry_policy(appointment.start_time, now),
                now=now,
            )
            # The at-most-once gate: flips to Sent in the same transaction as the enqueue,
            # so a later tick (or a scheduler restart) never claims this row again.
            mark_reminder_status(conn, appointment.reference, ReminderStatus.SENT)
            outbox_ids.append(outbox_id)
            sent += 1

    # Dispatch immediately (best-effort; never raises), as the booking route does.
    send_now(database_url, now, outbox_ids)

    # Fail any reminder whose appointment already started while this run (or the
    # scheduler) was down: the send window closed before a first claim.
    with db.transaction(database_url) as conn:
        failed = fail_expired_reminders(conn, now)

    logger.info(
        "reminder run: sent=%d skipped=%d failed=%d",
        sent,
        skipped,
        failed,
        extra={"layer": "jobs", "event": "reminder_run"},
    )
    return ReminderRun(sent=sent, skipped=skipped, failed=failed)


def run(database_url: str, now: datetime) -> ReminderRun:
    """Run the reminder job once (P7): take the lock, claim and send the due reminders.

    ``now`` is an aware UTC instant (the scheduler's tick; tests pass a fixed one). When
    another process already holds the job's advisory lock this run returns an all-zero
    ``ReminderRun`` without writing anything; an unseeded ``settings`` row raises
    ``SettingsNotFound``.
    """
    new_trace()
    with try_advisory_lock(database_url, _JOB_NAME) as acquired:
        if not acquired:
            logger.info(
                "reminder skipped: already running",
                extra={"layer": "jobs", "event": "job"},
            )
            return ReminderRun()
        return _run_locked(database_url, now)


def main(argv: list[str] | None = None) -> int:
    """Standalone entry point: wire the email sender from config, then run once.

    ``argv`` is accepted for parity with the other ``main`` entry points; the job takes
    no arguments. Registering the sender here is what makes
    ``python -m app.jobs.reminder`` work without ``app.main``'s composition root.
    """
    del argv  # no arguments yet

    settings = Settings()
    register_senders(settings)
    run(settings.database_url, datetime.now(UTC))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
