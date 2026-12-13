"""Outbox row access (P-ADR-004): enums, dataclasses and the six row functions.

``insert`` writes a ``pending`` row in the caller's already-open transaction, so the
domain change and its outbox row commit or vanish together. The retry job drains rows
through ``load_due`` (pending, due at ``now``, in ``next_attempt_at`` order, at most
``limit``), the immediate send re-checks freshly-committed ids through ``load_by_ids``,
and ``mark_sent``/``mark_retry``/``mark_failed`` apply the documented transition.
Every row carries the request's ``trace_id`` (P-ADR-007/X1) via ``current_trace_id()``.

Only the repository imports SQLAlchemy (P-ADR-006 rule 4).
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Any

import sqlalchemy as sa

from app.observability import current_trace_id
from app.repository import tables
from app.repository.db import engine


class OutboxStatus(StrEnum):
    """The three P-ADR-004 row states."""

    PENDING = "pending"
    SENT = "sent"
    FAILED = "failed"


@dataclass(frozen=True)
class RetryPolicy:
    """Backoff shape for one outbox row; ``max_attempts`` is the only required field.

    Base delay 60 s and cap 1800 s match the Google spec's 1→30-minute schedule.
    """

    max_attempts: int
    base_delay_seconds: int = 60
    cap_delay_seconds: int = 1800


@dataclass(frozen=True)
class OutboxRow:
    """A single outbox row as the repository exposes it to the jobs layer."""

    id: int
    channel: str
    idempotency_key: str
    payload: dict[str, Any]
    status: OutboxStatus
    attempts: int
    max_attempts: int
    base_delay_seconds: int
    cap_delay_seconds: int
    next_attempt_at: datetime
    created_at: datetime
    sent_at: datetime | None
    last_error: str | None
    trace_id: str


def _to_outbox(row: Mapping[str, Any]) -> OutboxRow:
    """Turn a database row mapping into ``OutboxRow`` (status string → enum)."""
    return OutboxRow(
        id=row["id"],
        channel=row["channel"],
        idempotency_key=row["idempotency_key"],
        payload=row["payload"],
        status=OutboxStatus(row["status"]),
        attempts=row["attempts"],
        max_attempts=row["max_attempts"],
        base_delay_seconds=row["base_delay_seconds"],
        cap_delay_seconds=row["cap_delay_seconds"],
        next_attempt_at=row["next_attempt_at"],
        created_at=row["created_at"],
        sent_at=row["sent_at"],
        last_error=row["last_error"],
        trace_id=row["trace_id"],
    )


def insert(
    conn: sa.Connection,
    *,
    channel: str,
    idempotency_key: str,
    payload: Mapping[str, Any],
    retry: RetryPolicy,
    now: datetime,
) -> int:
    """Write one ``pending`` row in the caller's open transaction; return its id.

    The row is due immediately (``next_attempt_at == created_at == now``, NFR-4), so the
    immediate post-commit send and a ≤1-minute retry cadence can meet the timeliness
    targets. ``trace_id`` is captured from ``current_trace_id()`` (P-ADR-007).
    """
    result = conn.execute(
        sa.insert(tables.outbox)
        .values(
            channel=channel,
            idempotency_key=idempotency_key,
            status=OutboxStatus.PENDING.value,
            trace_id=current_trace_id(),
            attempts=0,
            max_attempts=retry.max_attempts,
            base_delay_seconds=retry.base_delay_seconds,
            cap_delay_seconds=retry.cap_delay_seconds,
            payload=dict(payload),
            next_attempt_at=now,
            created_at=now,
            sent_at=None,
            last_error=None,
        )
        .returning(tables.outbox.c.id)
    )
    return result.scalar_one()


def _pending_only():
    return tables.outbox.c.status == OutboxStatus.PENDING.value


def has_idempotency_key(database_url: str, idempotency_key: str) -> bool:
    """Return ``True`` when any outbox row (any status) already carries ``idempotency_key``.

    This is the exactly-once guard behind the Google sync alert emails: a prior alert
    for the same ``(stage, reference)`` is never enqueued twice (UC-001.AC8).
    """
    stmt = (
        sa.select(sa.func.count())
        .select_from(tables.outbox)
        .where(tables.outbox.c.idempotency_key == idempotency_key)
    )
    with engine(database_url).connect() as conn:
        return conn.execute(stmt).scalar_one() > 0


def load_due(database_url: str, now: datetime, limit: int) -> list[OutboxRow]:
    """Return the ``pending`` rows due at ``now``, ascending by ``next_attempt_at``."""
    stmt = (
        sa.select(tables.outbox)
        .where(_pending_only(), tables.outbox.c.next_attempt_at <= now)
        .order_by(tables.outbox.c.next_attempt_at)
        .limit(limit)
    )
    with engine(database_url).connect() as conn:
        return [_to_outbox(row) for row in conn.execute(stmt).mappings()]


def load_by_ids(database_url: str, ids: Sequence[int]) -> list[OutboxRow]:
    """Return the still-``pending`` rows among ``ids`` (for the immediate send)."""
    stmt = (
        sa.select(tables.outbox)
        .where(tables.outbox.c.id.in_(ids), _pending_only())
        .order_by(tables.outbox.c.id)
    )
    with engine(database_url).connect() as conn:
        return [_to_outbox(row) for row in conn.execute(stmt).mappings()]


def _update(database_url: str, row_id: int, **values: Any) -> None:
    """Apply one row update in its own committed transaction.

    The ``WHERE status = 'pending'`` guard (P-ADR-004) means a transition only touches
    a still-pending row, so an overlapping send/retry cannot overwrite a row another
    process already sent or failed.
    """
    with engine(database_url).connect() as conn:
        with conn.begin():
            conn.execute(
                sa.update(tables.outbox)
                .where(tables.outbox.c.id == row_id, _pending_only())
                .values(**values)
            )


def mark_sent(database_url: str, row_id: int, sent_at: datetime) -> None:
    """Transition the row to ``sent``: set ``sent_at`` and clear ``last_error``."""
    _update(
        database_url,
        row_id,
        status=OutboxStatus.SENT.value,
        sent_at=sent_at,
        last_error=None,
    )


def mark_retry(
    database_url: str,
    row_id: int,
    *,
    attempts: int,
    next_attempt_at: datetime,
    last_error: str,
) -> None:
    """Reschedule a still-``pending`` row: set attempts/time/error, keep it pending."""
    _update(
        database_url,
        row_id,
        attempts=attempts,
        next_attempt_at=next_attempt_at,
        last_error=last_error,
    )


def mark_failed(database_url: str, row_id: int, *, last_error: str) -> None:
    """Transition the row to ``failed``, storing the (already masked) ``last_error``."""
    _update(
        database_url,
        row_id,
        status=OutboxStatus.FAILED.value,
        last_error=last_error,
    )


def re_enqueue_pending(database_url: str, channel: str, now: datetime) -> int:
    """Reset every still-``pending`` row on ``channel`` to due-now; return the count.

    After the owner reconnects (S-014/S-025) the pending ``google_calendar`` rows are
    re-due immediately so the sync handler creates their events on the next drain:
    ``next_attempt_at = now``, ``attempts = 0``, ``last_error = NULL``. Only ``pending``
    rows are touched — a row that already exhausted its window stays ``failed``.
    """
    stmt = (
        sa.update(tables.outbox)
        .where(
            _pending_only(),
            tables.outbox.c.channel == channel,
        )
        .values(next_attempt_at=now, attempts=0, last_error=None)
    )
    with engine(database_url).connect() as conn:
        with conn.begin():
            result = conn.execute(stmt)
    return result.rowcount
