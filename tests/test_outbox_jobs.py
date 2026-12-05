"""Dispatcher + retry job (S4) — send_now / run and the sender registry.

Covers the P-ADR-004 outbox semantics (registry + immediate send; TemporaryFailure
leaves a row pending, PermanentFailure marks it failed, unknown channels fail; the
idempotency key is stable across attempts and retries; the backoff doubles and caps
and exhaustion is terminal), P-ADR-007/X1 (the row's trace id is restored before
each send) and ADR-002 (last_error is masked). Also the P7 ``run`` shape: it only
processes due rows, never re-dispatches a sent row, and returns ``OutboxRun`` counts.

Each test registers its own fake sender under a unique channel, and a per-test
fixture empties the outbox table so the global `run`/`send_now` queries stay isolated.
"""

from datetime import UTC, datetime, timedelta

import pytest
import sqlalchemy as sa

from app.integrations import senders
from app.jobs import outbox as jobs
from app.observability import current_trace_id, new_trace
from app.repository import outbox as repo
from app.repository import tables

NOW = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)

TRACE_SEND = "0af7651916cd43dd8448eb211c80319c"  # pragma: allowlist secret
TRACE_RETRY = "4bf92f3577b34da6a3ce929d0e0e4736"  # pragma: allowlist secret
AMBIENT_TRACE = "f1e2d3c4b5a697887968574635241302"  # pragma: allowlist secret


@pytest.fixture(autouse=True)
def _clean_outbox(applied_migrations):
    """Empty the outbox table before each test (global queries need isolation)."""
    with sa.create_engine(applied_migrations).connect() as conn:
        with conn.begin():
            conn.execute(sa.delete(tables.outbox))
    yield


class _Sender:
    """A conforming sender that records every call (and the trace it ran under)."""

    def __init__(self) -> None:
        self.calls: list[dict] = []

    def send(self, *, payload, idempotency_key, trace_id) -> None:
        self.calls.append(
            {
                "payload": payload,
                "idempotency_key": idempotency_key,
                "trace_id": trace_id,
                "context_trace_id": current_trace_id(),
            }
        )


class _FailingSender:
    """A sender that always raises the given failure type."""

    def __init__(self, failure: type[Exception], message: str) -> None:
        self._failure = failure
        self._message = message
        self.calls: list[tuple] = []

    def send(self, *, payload, idempotency_key, trace_id) -> None:
        self.calls.append((payload, idempotency_key, trace_id))
        raise self._failure(self._message)


class _ScriptedSender:
    """A sender that raises/succeeds according to a script of failure types (None = ok)."""

    def __init__(self, outcomes: list[type[Exception] | None]) -> None:
        self._outcomes = list(outcomes)
        self.calls: list[tuple] = []

    def send(self, *, payload, idempotency_key, trace_id) -> None:
        self.calls.append((payload, idempotency_key, trace_id))
        outcome = self._outcomes.pop(0)
        if outcome is not None:
            raise outcome("scripted failure")


def _insert(
    url: str,
    *,
    channel: str,
    idempotency_key: str,
    now: datetime,
    trace_id: str,
    payload: dict | None = None,
    retry: repo.RetryPolicy | None = None,
) -> int:
    """Insert one committed pending row bound to a known trace id."""
    payload = payload if payload is not None else {"appointment_reference": idempotency_key}
    retry = retry if retry is not None else repo.RetryPolicy(max_attempts=3)
    with sa.create_engine(url).connect() as conn:
        with conn.begin():
            new_trace(trace_id)
            return repo.insert(
                conn,
                channel=channel,
                idempotency_key=idempotency_key,
                payload=payload,
                retry=retry,
                now=now,
            )


def _load(url: str, row_id: int) -> dict:
    """The raw outbox row with its database column values (status is a string)."""
    with sa.create_engine(url).connect() as conn:
        return dict(
            conn.execute(sa.select(tables.outbox).where(tables.outbox.c.id == row_id))
            .mappings()
            .one()
        )


@pytest.mark.req("P-ADR-004")
def test_send_now_dispatches(applied_migrations):
    """AC2: register_sender + send_now deliver a freshly-committed row."""
    sender = _Sender()
    jobs.register_sender("email", sender)
    payload = {"appointment_reference": "APPT-0001", "recipient": "jane@example.com"}
    row_id = _insert(
        applied_migrations,
        channel="email",
        idempotency_key="APPT-0001",
        payload=payload,
        now=NOW,
        trace_id=TRACE_SEND,
    )

    jobs.send_now(applied_migrations, NOW, [row_id])

    assert len(sender.calls) == 1
    call = sender.calls[0]
    assert call["payload"] == payload
    assert call["idempotency_key"] == "APPT-0001"
    assert call["trace_id"] == TRACE_SEND

    row = _load(applied_migrations, row_id)
    assert row["status"] == "sent"
    assert row["sent_at"] is not None


@pytest.mark.req("P-ADR-004")
def test_temporary_failure_leaves_pending(applied_migrations):
    """AC2: a TemporaryFailure leaves the row pending for the retry job."""
    sender = _FailingSender(senders.TemporaryFailure, "upstream unavailable")
    jobs.register_sender("email-retry", sender)
    row_id = _insert(
        applied_migrations,
        channel="email-retry",
        idempotency_key="retry-1",
        now=NOW,
        trace_id=TRACE_RETRY,
    )

    jobs.send_now(applied_migrations, NOW, [row_id])

    row = _load(applied_migrations, row_id)
    assert row["status"] == "pending"
    assert row["attempts"] == 1
    assert row["next_attempt_at"] == NOW + timedelta(seconds=60)


@pytest.mark.req("P-ADR-004")
def test_permanent_failure_marks_failed(applied_migrations):
    """AC2: a PermanentFailure marks the row failed (terminal, no retry)."""
    sender = _FailingSender(senders.PermanentFailure, "rejected")
    jobs.register_sender("email-reject", sender)
    row_id = _insert(
        applied_migrations,
        channel="email-reject",
        idempotency_key="reject-1",
        now=NOW,
        trace_id=TRACE_SEND,
    )

    jobs.send_now(applied_migrations, NOW, [row_id])

    row = _load(applied_migrations, row_id)
    assert row["status"] == "failed"
    assert row["last_error"] == "rejected"


@pytest.mark.req("P-ADR-004")
def test_unknown_channel_marks_failed(applied_migrations):
    """Edge case: a channel with no registered sender marks the row failed."""
    row_id = _insert(
        applied_migrations,
        channel="no-such-channel-004",
        idempotency_key="unknown-1",
        now=NOW,
        trace_id=TRACE_SEND,
    )

    jobs.send_now(applied_migrations, NOW, [row_id])

    row = _load(applied_migrations, row_id)
    assert row["status"] == "failed"


@pytest.mark.req("P-ADR-004")
def test_idempotency_key_stable_across_retries(applied_migrations):
    """AC3: the sender receives the same idempotency key on every attempt and retry."""
    sender = _ScriptedSender([senders.TemporaryFailure, None])
    jobs.register_sender("email-idem", sender)
    row_id = _insert(
        applied_migrations,
        channel="email-idem",
        idempotency_key="APPT-0007",
        now=NOW,
        trace_id=TRACE_RETRY,
    )

    jobs.run(applied_migrations, NOW, limit=100)  # attempt 1 -> temporary -> retry
    jobs.run(applied_migrations, NOW + timedelta(seconds=60), limit=100)  # attempt 2 -> ok

    assert len(sender.calls) == 2
    assert {call[1] for call in sender.calls} == {"APPT-0007"}
    assert {call[2] for call in sender.calls} == {TRACE_RETRY}

    row = _load(applied_migrations, row_id)
    assert row["status"] == "sent"
    assert row["idempotency_key"] == "APPT-0007"


@pytest.mark.req("P-ADR-004")
def test_backoff_schedule_doubles_and_caps(applied_migrations):
    """AC4: each TemporaryFailure reschedules at now + min(cap, base * 2**(failures-1))."""
    sender = _FailingSender(senders.TemporaryFailure, "still down")
    jobs.register_sender("email-backoff", sender)
    retry = repo.RetryPolicy(max_attempts=10, base_delay_seconds=60, cap_delay_seconds=1800)
    row_id = _insert(
        applied_migrations,
        channel="email-backoff",
        idempotency_key="backoff-1",
        retry=retry,
        now=NOW,
        trace_id=TRACE_RETRY,
    )

    current = NOW
    for failures in range(1, 7):  # 60, 120, 240, 480, 960, then capped at 1800
        jobs.run(applied_migrations, current, limit=100)
        row = _load(applied_migrations, row_id)
        assert row["status"] == "pending"
        assert row["attempts"] == failures
        delay = min(1800, 60 * (2 ** (failures - 1)))
        assert row["next_attempt_at"] == current + timedelta(seconds=delay)
        current = row["next_attempt_at"]


@pytest.mark.req("P-ADR-004")
def test_exhausted_row_marked_failed(applied_migrations):
    """AC4: once attempts reaches max_attempts the next failure marks it failed."""
    sender = _FailingSender(senders.TemporaryFailure, "still down")
    jobs.register_sender("email-exhaust", sender)
    retry = repo.RetryPolicy(max_attempts=3, base_delay_seconds=60, cap_delay_seconds=1800)
    row_id = _insert(
        applied_migrations,
        channel="email-exhaust",
        idempotency_key="exhaust-1",
        retry=retry,
        now=NOW,
        trace_id=TRACE_SEND,
    )

    jobs.run(applied_migrations, NOW, limit=100)
    assert _load(applied_migrations, row_id)["status"] == "pending"
    jobs.run(applied_migrations, NOW + timedelta(seconds=60), limit=100)
    assert _load(applied_migrations, row_id)["status"] == "pending"
    jobs.run(applied_migrations, NOW + timedelta(seconds=180), limit=100)

    row = _load(applied_migrations, row_id)
    assert row["status"] == "failed"
    assert row["last_error"] == "still down"


@pytest.mark.req("P-ADR-004")
def test_unexpected_sender_error_is_retryable(applied_migrations):
    """A non-integration sender error (a bug) is a temporary failure, not a crash.

    ``send_now`` must not raise; the row is rescheduled with the normal backoff and the
    error is stored masked (ADR-002), exactly like a ``TemporaryFailure``.
    """
    sender = _FailingSender(ValueError, "sender blew up: jane@example.com")
    jobs.register_sender("email-unexpected", sender)
    row_id = _insert(
        applied_migrations,
        channel="email-unexpected",
        idempotency_key="unexpected-1",
        now=NOW,
        trace_id=TRACE_SEND,
    )

    jobs.send_now(applied_migrations, NOW, [row_id])  # must not raise

    row = _load(applied_migrations, row_id)
    assert row["status"] == "pending"
    assert row["attempts"] == 1
    assert row["next_attempt_at"] == NOW + timedelta(seconds=60)
    assert "jane@example.com" not in row["last_error"]
    assert "***@***" in row["last_error"]


@pytest.mark.req("P7")
def test_unexpected_sender_error_does_not_abort_batch(applied_migrations):
    """One bad row (an unexpected error) never aborts run()'s drain of the rest."""
    bad = _FailingSender(senders.IntegrationError, "base integration failure")
    jobs.register_sender("email-bad", bad)
    good = _Sender()
    jobs.register_sender("email-good", good)

    bad_id = _insert(
        applied_migrations,
        channel="email-bad",
        idempotency_key="bad",
        now=NOW,
        trace_id=TRACE_SEND,
    )
    good_id = _insert(
        applied_migrations,
        channel="email-good",
        idempotency_key="good",
        now=NOW,
        trace_id=TRACE_RETRY,
    )

    result = jobs.run(applied_migrations, NOW, limit=100)

    assert _load(applied_migrations, bad_id)["status"] == "pending"
    assert _load(applied_migrations, good_id)["status"] == "sent"
    assert len(good.calls) == 1
    assert result.dispatched == 2
    assert result.sent == 1
    assert result.retried == 1


@pytest.mark.req("P-ADR-007")
@pytest.mark.req("X1")
def test_send_restores_row_trace_id(applied_migrations):
    """AC5: send_now restores the row's trace id, so the sender observes it."""
    sender = _Sender()
    jobs.register_sender("email-trace", sender)
    row_id = _insert(
        applied_migrations,
        channel="email-trace",
        idempotency_key="trace-1",
        now=NOW,
        trace_id=TRACE_SEND,
    )

    # Set a different ambient trace first to prove the row's own trace is restored.
    new_trace(AMBIENT_TRACE)
    jobs.send_now(applied_migrations, NOW, [row_id])

    assert len(sender.calls) == 1
    assert sender.calls[0]["trace_id"] == TRACE_SEND
    # The send runs under the original trace (X1 restore), not the ambient one.
    assert sender.calls[0]["context_trace_id"] == TRACE_SEND


@pytest.mark.req("ADR-002")
def test_last_error_is_masked(applied_migrations):
    """AC5: last_error is persisted masked (no customer email/phone)."""
    sender = _FailingSender(senders.PermanentFailure, "smtp refused for jane@example.com")
    jobs.register_sender("email-mask", sender)
    row_id = _insert(
        applied_migrations,
        channel="email-mask",
        idempotency_key="mask-1",
        now=NOW,
        trace_id=TRACE_SEND,
    )

    jobs.send_now(applied_migrations, NOW, [row_id])

    last_error = _load(applied_migrations, row_id)["last_error"]
    assert "jane@example.com" not in last_error
    assert "***@***" in last_error


@pytest.mark.req("P7")
def test_run_processes_only_due_rows(applied_migrations):
    """AC6: run(now) dispatches only rows with next_attempt_at <= now."""
    sender = _Sender()
    jobs.register_sender("email-due", sender)
    due_id = _insert(
        applied_migrations,
        channel="email-due",
        idempotency_key="due",
        now=NOW,
        trace_id=TRACE_SEND,
    )
    not_due_id = _insert(
        applied_migrations,
        channel="email-due",
        idempotency_key="not-due",
        now=NOW + timedelta(seconds=5),
        trace_id=TRACE_RETRY,
    )

    jobs.run(applied_migrations, NOW, limit=100)

    assert len(sender.calls) == 1
    assert _load(applied_migrations, due_id)["status"] == "sent"
    assert _load(applied_migrations, not_due_id)["status"] == "pending"


@pytest.mark.req("P7")
def test_run_returns_counts(applied_migrations):
    """AC6: run returns OutboxRun counts (dispatched/sent/retried/failed)."""
    ok = _Sender()
    jobs.register_sender("email-count-ok", ok)
    temp = _FailingSender(senders.TemporaryFailure, "down")
    jobs.register_sender("email-count-temp", temp)
    permanent = _FailingSender(senders.PermanentFailure, "rejected")
    jobs.register_sender("email-count-perm", permanent)

    _insert(
        applied_migrations,
        channel="email-count-ok",
        idempotency_key="c-ok",
        now=NOW,
        trace_id=TRACE_SEND,
    )
    _insert(
        applied_migrations,
        channel="email-count-temp",
        idempotency_key="c-retry",
        now=NOW,
        trace_id=TRACE_RETRY,
    )
    _insert(
        applied_migrations,
        channel="email-count-perm",
        idempotency_key="c-fail",
        now=NOW,
        trace_id=TRACE_SEND,
    )

    result = jobs.run(applied_migrations, NOW, limit=100)

    assert isinstance(result, jobs.OutboxRun)
    assert result.dispatched == 3
    assert result.sent == 1
    assert result.retried == 1
    assert result.failed == 1


@pytest.mark.req("P7")
def test_sent_row_not_redispatched(applied_migrations):
    """AC6: run never re-dispatches a row already sent."""
    sender = _Sender()
    jobs.register_sender("email-once", sender)
    row_id = _insert(
        applied_migrations,
        channel="email-once",
        idempotency_key="once-1",
        now=NOW,
        trace_id=TRACE_SEND,
    )

    jobs.send_now(applied_migrations, NOW, [row_id])  # sent
    jobs.run(applied_migrations, NOW + timedelta(seconds=1), limit=100)  # retry job

    assert len(sender.calls) == 1
    assert _load(applied_migrations, row_id)["status"] == "sent"
