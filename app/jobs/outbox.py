"""Outbox dispatcher and retry job (P-ADR-004, P7): the sender registry, ``send_now``
(the immediate best-effort post-commit send) and ``run`` (the P7 retry job).

A channel is wired into the module-level registry with ``register_sender``; the email
and Google senders plug in later (S-005/S-006), leaving this module the mechanism
only. ``send_now`` re-checks freshly-committed row ids (``load_by_ids``) and ``run``
drains due rows (``load_due``), both through one shared dispatch:

* restore ``new_trace(row.trace_id)`` so the sender observes the original trace id
  (P-ADR-007/X1);
* an unknown channel marks the row ``failed``;
* success marks it ``sent``; ``PermanentFailure`` marks it ``failed``;
* ``TemporaryFailure`` either marks it ``failed`` once ``attempts`` reaches
  ``max_attempts`` or reschedules it at ``now + min(cap, base * 2 ** attempts)``
  (exponential backoff, capped — NFR-4 1→30-minute schedule);
* ``GrantRevoked`` first records the revoked connection via ``on_revoked`` (S-025) and
  then follows the same ordinary retry path;
* any other sender exception is treated the same retryable way, so one bad row never
  aborts ``run``'s drain or makes ``send_now`` raise;
* ``last_error`` is stored ``mask_pii``-ed (ADR-002).

Every row's outcome is its own committed transaction (the repository functions), and
the stable ``idempotency_key`` de-duplicates a user-surface send racing the retry job.
Only the repository imports SQLAlchemy (P-ADR-006 rule 4); this module imports the
repository and integrations, never ``sqlalchemy``/``httpx``.
"""

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any, Protocol

from app.integrations import senders
from app.observability import mask_pii, new_trace
from app.repository import outbox as repo
from app.repository.jobs import try_advisory_lock

if TYPE_CHECKING:
    from collections.abc import Sequence

logger = logging.getLogger("app.jobs")

_JOB_NAME = "outbox"

_registry: dict[str, senders.Sender] = {}


def register_sender(channel: str, sender: senders.Sender) -> None:
    """Wire ``sender`` into the registry under ``channel``."""
    _registry[channel] = sender


class SyncHandler(Protocol):
    """A per-channel sync hook the dispatcher notifies around row transitions.

    Values are duck-typed (the service layer never imports the jobs layer), so the
    in-process handler just needs these four methods. Each runs under the row's
    restored trace id (P-ADR-007/X1) and gets the row as loaded by the repository.
    """

    def on_sent(self, row: repo.OutboxRow, result: Any) -> None:
        """Called after ``mark_sent``; ``result`` is the sender's return value."""
        ...

    def on_retry(self, row: repo.OutboxRow, now: datetime) -> None:
        """Called after a retryable failure reschedules the row (still pending)."""
        ...

    def on_failed(self, row: repo.OutboxRow) -> None:
        """Called after ``mark_failed`` (PermanentFailure or retry exhaustion)."""
        ...

    def on_revoked(self, row: repo.OutboxRow, now: datetime) -> None:
        """Called when the sender reports a revoked grant, before the normal retry."""
        ...


_sync_registry: dict[str, SyncHandler] = {}


def register_sync(channel: str, handler: SyncHandler) -> None:
    """Wire ``handler`` into the sync registry under ``channel``."""
    _sync_registry[channel] = handler


@dataclass(frozen=True)
class OutboxRun:
    """Counts for one ``run``: rows attempted, and how each resolved."""

    dispatched: int = 0
    sent: int = 0
    retried: int = 0
    failed: int = 0


def _retry_or_fail(
    database_url: str,
    now: datetime,
    row: repo.OutboxRow,
    error: str,
    sync: SyncHandler | None,
) -> str:
    """Resolve a retryable failure for ``row``; return "retried" or "failed".

    Reached on ``TemporaryFailure`` and on any unexpected sender error (a bug or an
    unmapped transport failure), which the outbox treats as retryable so one bad row can
    never abort ``run``'s drain or make ``send_now`` raise. The error is ``mask_pii``-ed
    (ADR-002) before persisting, and once ``attempts`` reaches ``max_attempts`` the row
    is terminal, matching the documented backoff schedule. The channel's sync handler is
    notified of the reschedule (``on_retry``) or terminal transition (``on_failed``).
    """
    if row.attempts + 1 >= row.max_attempts:
        repo.mark_failed(database_url, row.id, last_error=mask_pii(error))
        if sync is not None:
            sync.on_failed(row)
        return "failed"
    delay = min(row.cap_delay_seconds, row.base_delay_seconds * (2**row.attempts))
    repo.mark_retry(
        database_url,
        row.id,
        attempts=row.attempts + 1,
        next_attempt_at=now + timedelta(seconds=delay),
        last_error=mask_pii(error),
    )
    if sync is not None:
        sync.on_retry(row, now)
    return "retried"


def _dispatch(database_url: str, now: datetime, row: repo.OutboxRow) -> str:
    """Dispatch one already-loaded row; return its outcome ("sent"/"retried"/"failed")."""
    # P-ADR-007/X1: restore the row's own trace so the sender sees the original id.
    new_trace(row.trace_id)

    sender = _registry.get(row.channel)
    sync = _sync_registry.get(row.channel)
    if sender is None:
        repo.mark_failed(
            database_url,
            row.id,
            last_error=f"no sender registered for channel {row.channel!r}",
        )
        return "failed"

    try:
        result = sender.send(
            payload=row.payload,
            idempotency_key=row.idempotency_key,
            trace_id=row.trace_id,
        )
    except senders.PermanentFailure as exc:
        repo.mark_failed(database_url, row.id, last_error=mask_pii(str(exc)))
        if sync is not None:
            sync.on_failed(row)
        return "failed"
    except senders.TemporaryFailure as exc:
        return _retry_or_fail(database_url, now, row, str(exc), sync)
    except senders.GrantRevoked as exc:
        # S-025: record the revocation once, then the ordinary retryable path (never parked).
        if sync is not None:
            sync.on_revoked(row, now)
        return _retry_or_fail(database_url, now, row, str(exc), sync)
    except Exception as exc:  # noqa: BLE001 - any unexpected sender error is retryable
        return _retry_or_fail(database_url, now, row, str(exc), sync)

    repo.mark_sent(database_url, row.id, sent_at=now)
    if sync is not None:
        sync.on_sent(row, result)
    return "sent"


def send_now(database_url: str, now: datetime, row_ids: "Sequence[int]") -> None:
    """Immediate best-effort dispatch of freshly-committed rows; never raises.

    Only the still-pending rows among ``row_ids`` are dispatched; a failure advances
    the row rather than propagating.
    """
    for row in repo.load_by_ids(database_url, row_ids):
        _dispatch(database_url, now, row)


def run(database_url: str, now: datetime, *, limit: int = 100) -> OutboxRun:
    """The P7 retry job: drain the due rows and return the ``OutboxRun`` counts.

    Starts its own run trace, takes the job's advisory lock (P7 "one run at a
    time"), and when another process already holds it logs "skipped" and returns
    an all-zero result without loading any rows. Otherwise loads pending rows
    with ``next_attempt_at <= now`` in due order and dispatches each.
    """
    new_trace()
    with try_advisory_lock(database_url, _JOB_NAME) as acquired:
        if not acquired:
            logger.info(
                "outbox skipped: already running",
                extra={"layer": "jobs", "event": "job"},
            )
            return OutboxRun()
        counts = {"dispatched": 0, "sent": 0, "retried": 0, "failed": 0}
        for row in repo.load_due(database_url, now, limit):
            counts["dispatched"] += 1
            counts[_dispatch(database_url, now, row)] += 1
        return OutboxRun(**counts)
