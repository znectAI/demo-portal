"""Email-log row access (R-INT-14): the ``email_log`` functions.

Every attempt at an email is recorded as a single row per email — one row is created on the
first attempt and updated on retries, keyed on ``(type, appointment_reference,
scheduled_time, trace_id)`` so a confirmation, its reminder, a differently-scheduled email
and a distinct send series never collide. ``record_sent`` marks the row ``Sent`` and stamps
``sent_time``; ``record_failed`` marks it ``Failed`` and leaves an earlier success's
``sent_time`` intact; both increment ``attempts`` and write the attempt's ``trace_id``
(P-ADR-007/X1). ``find_by_trace_id`` resolves the delivery webhook's reports back to the
original rows, and ``mark_bounced`` hard-fails a row (P4).

Only the repository imports SQLAlchemy (P-ADR-006 rule 4).
"""

from datetime import datetime

import sqlalchemy as sa
from sqlalchemy.engine import Connection

from app.canonical.enums import EmailLogStatus, EmailLogType
from app.canonical.models import EmailLog
from app.repository import tables
from app.repository.db import engine
from app.repository.mappers import email_log_from_row


def _natural_key(
    type: EmailLogType,
    appointment_reference: str | None,
    scheduled_time: datetime,
    trace_id: str,
) -> sa.ColumnElement[bool]:
    """The insert-or-update key: ``(type, appointment_reference, scheduled_time, trace_id)``.

    ``appointment_reference`` is nullable for non-appointment kinds (S-017/S-018), so the
    comparison must be NULL-safe (``IS NOT DISTINCT FROM``), which ordinary ``=`` is not.
    ``trace_id`` completes the key so a distinct send series (a different trace) is never
    merged into another's row, while an outbox retry — which restores the original trace id
    (P-ADR-007) — upserts the same row.
    """
    return sa.and_(
        tables.email_log.c.type == type.value,
        tables.email_log.c.appointment_reference.is_not_distinct_from(appointment_reference),
        tables.email_log.c.scheduled_time == scheduled_time,
        tables.email_log.c.trace_id == trace_id,
    )


def _record(
    database_url: str,
    *,
    type: EmailLogType,
    appointment_reference: str | None,
    recipient: str,
    scheduled_time: datetime,
    trace_id: str,
    now: datetime,
    status: EmailLogStatus,
    set_sent_time: bool,
) -> EmailLog:
    """Insert-or-update one attempt and return the resulting canonical ``EmailLog``.

    A new natural key inserts an ``attempts=1`` row; an existing key increments ``attempts``
    and applies the new ``status``/``trace_id``. ``set_sent_time`` distinguishes ``record_sent``
    (stamps ``sent_time=now``) from ``record_failed`` (leaves ``sent_time`` intact).
    """
    with engine(database_url).connect() as conn:
        with conn.begin():
            existing = conn.execute(
                sa.select(
                    tables.email_log.c.id,
                    tables.email_log.c.attempts,
                )
                .where(_natural_key(type, appointment_reference, scheduled_time, trace_id))
                .with_for_update()
            ).first()

            if existing is None:
                inserted = conn.execute(
                    sa.insert(tables.email_log)
                    .values(
                        appointment_reference=appointment_reference,
                        type=type.value,
                        recipient=recipient,
                        scheduled_time=scheduled_time,
                        sent_time=now if set_sent_time else None,
                        status=status.value,
                        attempts=1,
                        trace_id=trace_id,
                    )
                    .returning(tables.email_log)
                )
                row = inserted.mappings().one()
            else:
                values: dict[str, object] = {
                    "status": status.value,
                    "attempts": existing.attempts + 1,
                    "trace_id": trace_id,
                }
                if set_sent_time:
                    values["sent_time"] = now
                conn.execute(
                    sa.update(tables.email_log)
                    .where(tables.email_log.c.id == existing.id)
                    .values(**values)
                )
                row = (
                    conn.execute(
                        sa.select(tables.email_log).where(tables.email_log.c.id == existing.id)
                    )
                    .mappings()
                    .one()
                )

    return email_log_from_row(row)


def record_skipped(
    conn: sa.Connection,
    *,
    type: EmailLogType,
    appointment_reference: str,
    recipient: str,
    scheduled_time: datetime,
    trace_id: str,
    now: datetime,
) -> int:
    """Insert one ``Skipped`` email-log row in the caller's transaction; return its id.

    A reminder whose time was already past at booking is recorded without ever being
    queued (UC-002.AC3): ``attempts=0`` and ``sent_time=NULL`` because nothing was sent.
    ``now`` is accepted for signature parity with the sender's record functions but is
    not stored on a skipped row.
    """
    del now  # a skip is never sent, so there is no send instant to record
    result = conn.execute(
        sa.insert(tables.email_log)
        .values(
            appointment_reference=appointment_reference,
            type=type.value,
            recipient=recipient,
            scheduled_time=scheduled_time,
            sent_time=None,
            status=EmailLogStatus.SKIPPED.value,
            attempts=0,
            trace_id=trace_id,
        )
        .returning(tables.email_log.c.id)
    )
    return result.scalar_one()


def record_sent(
    database_url: str,
    *,
    type: EmailLogType,
    appointment_reference: str | None,
    recipient: str,
    scheduled_time: datetime,
    trace_id: str,
    now: datetime,
) -> EmailLog:
    """Record a successful attempt: upsert to ``Sent``, stamp ``sent_time=now``."""
    return _record(
        database_url,
        type=type,
        appointment_reference=appointment_reference,
        recipient=recipient,
        scheduled_time=scheduled_time,
        trace_id=trace_id,
        now=now,
        status=EmailLogStatus.SENT,
        set_sent_time=True,
    )


def record_failed(
    database_url: str,
    *,
    type: EmailLogType,
    appointment_reference: str | None,
    recipient: str,
    scheduled_time: datetime,
    trace_id: str,
    now: datetime,
) -> EmailLog:
    """Record a failed attempt: upsert to ``Failed``, leaving ``sent_time`` intact."""
    return _record(
        database_url,
        type=type,
        appointment_reference=appointment_reference,
        recipient=recipient,
        scheduled_time=scheduled_time,
        trace_id=trace_id,
        now=now,
        status=EmailLogStatus.FAILED,
        set_sent_time=False,
    )


def find_by_trace_id(database_url: str, trace_id: str) -> list[EmailLog]:
    """Return every email_log row recorded under ``trace_id``, in insertion order."""
    stmt = (
        sa.select(tables.email_log)
        .where(tables.email_log.c.trace_id == trace_id)
        .order_by(tables.email_log.c.id)
    )
    with engine(database_url).connect() as conn:
        return [email_log_from_row(row) for row in conn.execute(stmt).mappings()]


def mark_bounced(database_url: str, email_log_id: int) -> None:
    """Hard-fail an email_log row (a bounce is definitive, P4)."""
    with engine(database_url).connect() as conn:
        with conn.begin():
            conn.execute(
                sa.update(tables.email_log)
                .where(tables.email_log.c.id == email_log_id)
                .values(status=EmailLogStatus.FAILED.value)
            )


def delete_by_recipient(conn: Connection, recipient: str) -> int:
    """Delete every email-log row to ``recipient`` (case-insensitive) and count them (S-023).

    Runs inside the caller's transaction so a privacy delete can remove the email-log rows
    atomically with the appointment anonymisation and the audit row (X2).
    """
    result = conn.execute(
        sa.delete(tables.email_log).where(
            sa.func.lower(tables.email_log.c.recipient) == recipient.lower()
        )
    )
    return result.rowcount
