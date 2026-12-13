"""Dispatcher sync hooks (S4) — ``register_sync`` and the ``on_sent``/``on_retry``/
``on_failed`` calls.

Covers the P-ADR-004 outbox dispatcher's sync-handler registry: ``register_sync`` wires a
handler per channel (a sibling of ``register_sender``) and ``_dispatch`` calls ``on_sent``
after ``mark_sent``, ``on_retry`` after a retryable reschedule, and ``on_failed`` after
``mark_failed`` — each under the row's restored trace id (P-ADR-007/X1).

Each test registers its own fake sender and a recording handler under a unique channel; a
per-test fixture empties the outbox so the global ``run``/``send_now`` queries stay isolated.
"""

from datetime import UTC, datetime, timedelta
from typing import Protocol

import pytest
import sqlalchemy as sa

from app.integrations import senders
from app.jobs import outbox as jobs
from app.observability import current_trace_id, new_trace
from app.repository import outbox as repo
from app.repository import tables

NOW = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)

TRACE_SYNC = "0af7651916cd43dd8448eb211c80319c"  # pragma: allowlist secret
TRACE_AMBIENT = "4bf92f3577b34da6a3ce929d0e0e4736"  # pragma: allowlist secret


class _RecordingHandler:
    """A duck-typed sync handler that records every call and the trace it ran under."""

    def __init__(self) -> None:
        self.sent: list[tuple] = []
        self.retries: list[tuple] = []
        self.failed: list[tuple] = []

    def on_sent(self, row, result) -> None:
        self.sent.append((row, result, current_trace_id()))

    def on_retry(self, row, now) -> None:
        self.retries.append((row, now, current_trace_id()))

    def on_failed(self, row) -> None:
        self.failed.append((row, current_trace_id()))


class _ReturnSender:
    """A conforming sender that returns a partner reference on success."""

    def __init__(self, result: object) -> None:
        self._result = result

    def send(self, *, payload, idempotency_key, trace_id):
        return self._result


class _RaiseSender:
    """A sender that always raises the given failure type."""

    def __init__(self, failure: type[Exception], message: str) -> None:
        self._failure = failure
        self._message = message

    def send(self, *, payload, idempotency_key, trace_id):
        raise self._failure(self._message)


class _RevokeSender:
    """A sender that raises ``senders.GrantRevoked`` (S-025)."""

    def send(self, *, payload, idempotency_key, trace_id):
        raise senders.GrantRevoked("revoked grant")


class _RevokeRecordingHandler:
    """Records the revocation hook and any normal retry/fail hooks around it."""

    def __init__(self) -> None:
        self.revoked: list[tuple] = []
        self.retries: list[tuple] = []
        self.failed: list[tuple] = []

    def on_revoked(self, row, now) -> None:
        self.revoked.append((row, now, current_trace_id()))

    def on_retry(self, row, now) -> None:
        self.retries.append((row, now))

    def on_failed(self, row) -> None:
        self.failed.append((row, current_trace_id()))


@pytest.fixture(autouse=True)
def _clean_outbox(applied_migrations):
    with sa.create_engine(applied_migrations).connect() as conn:
        with conn.begin():
            conn.execute(sa.delete(tables.outbox))
    yield


def _insert(
    url: str,
    *,
    channel: str,
    idempotency_key: str,
    now: datetime,
    trace_id: str,
    retry: repo.RetryPolicy | None = None,
) -> int:
    retry = retry if retry is not None else repo.RetryPolicy(max_attempts=10)
    with sa.create_engine(url).connect() as conn:
        with conn.begin():
            new_trace(trace_id)
            return repo.insert(
                conn,
                channel=channel,
                idempotency_key=idempotency_key,
                payload={
                    "calendar_id": "primary",
                    "event": {"summary": "Appointment: A. Customer"},
                },
                retry=retry,
                now=now,
            )


def _load(url: str, row_id: int) -> dict:
    with sa.create_engine(url).connect() as conn:
        return dict(
            conn.execute(sa.select(tables.outbox).where(tables.outbox.c.id == row_id))
            .mappings()
            .one()
        )


def test_sync_handler_protocol_shape():
    """SyncHandler is a Protocol exposing on_sent / on_retry / on_failed."""
    assert issubclass(jobs.SyncHandler, Protocol)

    members = set(dir(jobs.SyncHandler))
    members.update(getattr(jobs.SyncHandler, "__annotations__", {}))
    assert {"on_sent", "on_retry", "on_failed"} <= members


def test_sync_handler_protocol_exposes_on_revoked():
    """S-025: the protocol gains the revocation hook alongside the existing three."""
    members = set(dir(jobs.SyncHandler))
    members.update(getattr(jobs.SyncHandler, "__annotations__", {}))
    assert "on_revoked" in members


@pytest.mark.req("P-ADR-004")
def test_on_sent_invoked_after_success_with_result(applied_migrations):
    """on_sent runs once a row is marked sent, receiving the sender's return value."""
    sender = _ReturnSender("event-1")
    handler = _RecordingHandler()
    jobs.register_sender("sync-ok", sender)
    jobs.register_sync("sync-ok", handler)
    row_id = _insert(
        applied_migrations,
        channel="sync-ok",
        idempotency_key="APT-0001",
        now=NOW,
        trace_id=TRACE_SYNC,
    )

    jobs.run(applied_migrations, NOW, limit=100)

    assert len(handler.sent) == 1
    row, result, _ = handler.sent[0]
    assert row.idempotency_key == "APT-0001"
    assert result == "event-1"
    assert handler.retries == []
    assert handler.failed == []
    assert _load(applied_migrations, row_id)["status"] == "sent"


@pytest.mark.req("P-ADR-004")
def test_on_retry_invoked_after_temporary_failure(applied_migrations):
    """on_retry runs once a TemporaryFailure reschedules the row, with the run's now."""
    sender = _RaiseSender(senders.TemporaryFailure, "upstream down")
    handler = _RecordingHandler()
    jobs.register_sender("sync-retry", sender)
    jobs.register_sync("sync-retry", handler)
    row_id = _insert(
        applied_migrations,
        channel="sync-retry",
        idempotency_key="APT-0001",
        now=NOW,
        trace_id=TRACE_SYNC,
    )

    jobs.run(applied_migrations, NOW, limit=100)

    assert len(handler.retries) == 1
    row, now, _ = handler.retries[0]
    assert row.idempotency_key == "APT-0001"
    assert now == NOW
    assert handler.sent == []
    assert handler.failed == []

    stored = _load(applied_migrations, row_id)
    assert stored["status"] == "pending"
    assert stored["attempts"] == 1


@pytest.mark.req("P-ADR-004")
def test_on_failed_invoked_after_permanent_failure(applied_migrations):
    """on_failed runs once a PermanentFailure marks the row failed."""
    sender = _RaiseSender(senders.PermanentFailure, "rejected")
    handler = _RecordingHandler()
    jobs.register_sender("sync-reject", sender)
    jobs.register_sync("sync-reject", handler)
    row_id = _insert(
        applied_migrations,
        channel="sync-reject",
        idempotency_key="APT-0001",
        now=NOW,
        trace_id=TRACE_SYNC,
    )

    jobs.run(applied_migrations, NOW, limit=100)

    assert len(handler.failed) == 1
    assert handler.failed[0][0].idempotency_key == "APT-0001"
    assert handler.sent == []
    assert handler.retries == []
    assert _load(applied_migrations, row_id)["status"] == "failed"


@pytest.mark.req("P-ADR-004")
@pytest.mark.req("P7")
def test_on_failed_invoked_after_exhaustion(applied_migrations):
    """on_failed runs when the retries exhaust, after the earlier on_retry calls."""
    sender = _RaiseSender(senders.TemporaryFailure, "still down")
    handler = _RecordingHandler()
    jobs.register_sender("sync-exhaust", sender)
    jobs.register_sync("sync-exhaust", handler)
    retry = repo.RetryPolicy(max_attempts=2, base_delay_seconds=60, cap_delay_seconds=1800)
    row_id = _insert(
        applied_migrations,
        channel="sync-exhaust",
        idempotency_key="APT-0001",
        now=NOW,
        trace_id=TRACE_SYNC,
        retry=retry,
    )

    jobs.run(applied_migrations, NOW, limit=100)  # attempt 1 -> retry
    jobs.run(applied_migrations, NOW + timedelta(seconds=60), limit=100)  # attempt 2 -> failed

    assert len(handler.retries) == 1
    assert len(handler.failed) == 1
    assert _load(applied_migrations, row_id)["status"] == "failed"


@pytest.mark.req("X1")
@pytest.mark.req("P-ADR-007")
def test_sync_handler_sees_restored_row_trace_id(applied_migrations):
    """The sync hook runs under the row's restored trace id (not the ambient one)."""
    sender = _ReturnSender("event-1")
    handler = _RecordingHandler()
    jobs.register_sender("sync-trace", sender)
    jobs.register_sync("sync-trace", handler)
    _insert(
        applied_migrations,
        channel="sync-trace",
        idempotency_key="APT-0001",
        now=NOW,
        trace_id=TRACE_SYNC,
    )

    new_trace(TRACE_AMBIENT)
    jobs.run(applied_migrations, NOW, limit=100)

    assert len(handler.sent) == 1
    row, _, context_trace = handler.sent[0]
    assert row.trace_id == TRACE_SYNC
    assert context_trace == TRACE_SYNC


@pytest.mark.req("P-ADR-004")
@pytest.mark.req("UC-004.AC2")
def test_on_revoked_invoked_on_grant_revoked_then_normal_retry(applied_migrations):
    """S-025: GrantRevoked calls on_revoked, then the ordinary retry path (no parking)."""
    sender = _RevokeSender()
    handler = _RevokeRecordingHandler()
    jobs.register_sender("sync-revoked", sender)
    jobs.register_sync("sync-revoked", handler)
    row_id = _insert(
        applied_migrations,
        channel="sync-revoked",
        idempotency_key="APT-0001",
        now=NOW,
        trace_id=TRACE_SYNC,
        retry=repo.RetryPolicy(max_attempts=10),
    )

    jobs.run(applied_migrations, NOW, limit=100)

    assert len(handler.revoked) == 1
    row, now, context_trace = handler.revoked[0]
    assert row.idempotency_key == "APT-0001"
    assert now == NOW
    assert context_trace == TRACE_SYNC

    # The ordinary retry path still runs (on_retry fires) and no failure is recorded yet.
    assert len(handler.retries) == 1
    assert handler.failed == []

    stored = _load(applied_migrations, row_id)
    assert stored["status"] == "pending"
    assert stored["attempts"] == 1  # never parked, never failed on the first attempt
