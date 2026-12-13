"""Repository outbox access (S2) — the enums, dataclasses and row functions.

Covers P-ADR-004 (the insert is in the caller's transaction and rolls back with
it; the idempotency key and payload round-trip), P-ADR-007 (``insert`` stores
``current_trace_id()``) and NFR-4 (a fresh row is due immediately). Also the
step's own interfaces: ``OutboxStatus``/``RetryPolicy``/``OutboxRow`` and
``load_due``/``load_by_ids``/``mark_sent``/``mark_retry``/``mark_failed``.

The DB-backed tests share the session-scoped ``applied_migrations`` fixture; a
per-test fixture empties the outbox table so global queries stay isolated.
"""

from dataclasses import fields
from datetime import UTC, datetime, timedelta

import pytest
import sqlalchemy as sa

from app.observability import new_trace
from app.repository import outbox, tables

NOW = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)

TRACE_INSERT = "0af7651916cd43dd8448eb211c80319c"  # pragma: allowlist secret
TRACE_CAPTURE = "4bf92f3577b34da6a3ce929d0e0e4736"  # pragma: allowlist secret


@pytest.fixture(autouse=True)
def _clean_outbox(applied_migrations):
    """Empty the outbox table before each test (global queries need isolation)."""
    with sa.create_engine(applied_migrations).connect() as conn:
        with conn.begin():
            conn.execute(sa.delete(tables.outbox))
    yield


def _insert(
    url: str,
    *,
    channel: str = "email",
    idempotency_key: str = "APPT-0001",
    payload: dict | None = None,
    retry: outbox.RetryPolicy | None = None,
    now: datetime = NOW,
    trace_id: str = TRACE_INSERT,
) -> int:
    """Insert one committed pending row (the source row of every DB assertion)."""
    payload = payload if payload is not None else {"appointment_reference": idempotency_key}
    retry = retry if retry is not None else outbox.RetryPolicy(max_attempts=3)
    with sa.create_engine(url).connect() as conn:
        with conn.begin():
            new_trace(trace_id)
            return outbox.insert(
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


def test_outbox_status_values():
    """S2: the three status values are the P-ADR-004 states."""
    assert outbox.OutboxStatus.PENDING.value == "pending"
    assert outbox.OutboxStatus.SENT.value == "sent"
    assert outbox.OutboxStatus.FAILED.value == "failed"


def test_retry_policy_defaults():
    """S2: max_attempts is required; the backoff defaults are base 60s / cap 1800s."""
    policy = outbox.RetryPolicy(max_attempts=5)
    assert policy.max_attempts == 5
    assert policy.base_delay_seconds == 60
    assert policy.cap_delay_seconds == 1800

    custom = outbox.RetryPolicy(max_attempts=2, base_delay_seconds=30, cap_delay_seconds=900)
    assert custom.base_delay_seconds == 30
    assert custom.cap_delay_seconds == 900


def test_retry_policy_requires_max_attempts():
    """S2: ``max_attempts`` is a required field."""
    with pytest.raises(TypeError):
        outbox.RetryPolicy()


def test_outbox_row_fields():
    """S2: OutboxRow carries exactly the fields the repository exposes."""
    assert {field.name for field in fields(outbox.OutboxRow)} == {
        "id",
        "channel",
        "idempotency_key",
        "payload",
        "status",
        "attempts",
        "max_attempts",
        "base_delay_seconds",
        "cap_delay_seconds",
        "next_attempt_at",
        "created_at",
        "sent_at",
        "last_error",
        "trace_id",
    }


@pytest.mark.req("P-ADR-004")
def test_insert_is_atomic_with_transaction(applied_migrations):
    """AC1: insert writes in the caller's transaction; a rollback leaves no row."""
    engine = sa.create_engine(applied_migrations)

    with engine.connect() as conn:
        transaction = conn.begin()
        try:
            new_trace(TRACE_INSERT)
            row_id = outbox.insert(
                conn,
                channel="email",
                idempotency_key="atomic-1",
                payload={"n": 1},
                retry=outbox.RetryPolicy(max_attempts=3),
                now=NOW,
            )
            count = conn.execute(
                sa.select(sa.func.count())
                .select_from(tables.outbox)
                .where(tables.outbox.c.id == row_id)
            ).scalar_one()
            assert count == 1  # visible inside the open transaction
        finally:
            transaction.rollback()

    # The domain change and its outbox row commit or vanish together.
    with engine.connect() as conn:
        count = conn.execute(
            sa.select(sa.func.count())
            .select_from(tables.outbox)
            .where(tables.outbox.c.id == row_id)
        ).scalar_one()
    assert count == 0


@pytest.mark.req("NFR-4")
def test_fresh_row_due_immediately(applied_migrations):
    """AC7: a fresh row is due right away (next_attempt_at == created_at == now)."""
    row_id = _insert(applied_migrations, now=NOW)
    row = _load(applied_migrations, row_id)

    assert row["status"] == "pending"
    assert row["attempts"] == 0
    assert row["next_attempt_at"] == NOW
    assert row["created_at"] == NOW
    assert row["next_attempt_at"] == row["created_at"]


@pytest.mark.req("P-ADR-007")
def test_insert_captures_current_trace_id(applied_migrations):
    """AC5: insert stores ``current_trace_id()`` (the trace bound to the caller)."""
    row_id = _insert(applied_migrations, trace_id=TRACE_CAPTURE)
    row = _load(applied_migrations, row_id)
    assert row["trace_id"] == TRACE_CAPTURE


@pytest.mark.req("P-ADR-004")
def test_insert_stores_idempotency_key_and_payload(applied_migrations):
    """AC3: the row carries the stable idempotency key, payload and retry policy."""
    payload = {"appointment_reference": "APPT-0007", "kind": "confirmation"}
    row_id = _insert(applied_migrations, idempotency_key="APPT-0007", payload=payload)

    row = _load(applied_migrations, row_id)
    assert row["idempotency_key"] == "APPT-0007"
    assert row["payload"] == payload
    assert row["status"] == "pending"
    assert row["max_attempts"] == 3
    assert row["base_delay_seconds"] == 60
    assert row["cap_delay_seconds"] == 1800


def test_load_due_filters_orders_limits(applied_migrations):
    """S2: load_due keeps pending rows due at now, ordered, capped at limit."""
    early = _insert(
        applied_migrations, idempotency_key="due-early", now=NOW - timedelta(seconds=10)
    )
    later = _insert(applied_migrations, idempotency_key="due-later", now=NOW - timedelta(seconds=5))
    future = _insert(applied_migrations, idempotency_key="not-due", now=NOW + timedelta(seconds=30))

    all_due = outbox.load_due(applied_migrations, NOW, limit=10)
    due_ids = [row.id for row in all_due]
    assert future not in due_ids
    assert due_ids == [early, later]  # future excluded; ascending by next_attempt_at
    assert all(isinstance(row, outbox.OutboxRow) for row in all_due)
    assert all(row.status == outbox.OutboxStatus.PENDING for row in all_due)

    limited = outbox.load_due(applied_migrations, NOW, limit=1)
    assert [row.id for row in limited] == [early]


def test_load_by_ids_returns_only_pending(applied_migrations):
    """S2: load_by_ids returns the still-pending rows among the ids (for send_now)."""
    first = _insert(applied_migrations, idempotency_key="ids-1", now=NOW)
    second = _insert(applied_migrations, idempotency_key="ids-2", now=NOW)
    outbox.mark_sent(applied_migrations, first, sent_at=NOW + timedelta(seconds=1))

    rows = outbox.load_by_ids(applied_migrations, [first, second])
    assert [row.id for row in rows] == [second]
    assert rows[0].status == outbox.OutboxStatus.PENDING


def test_mark_sent_sets_status_and_clears_error(applied_migrations):
    """S2: mark_sent → status sent, sent_at set, last_error cleared."""
    row_id = _insert(applied_migrations, now=NOW)
    outbox.mark_retry(
        applied_migrations,
        row_id,
        attempts=1,
        next_attempt_at=NOW + timedelta(seconds=60),
        last_error="temporary failure",
    )

    outbox.mark_sent(applied_migrations, row_id, sent_at=NOW + timedelta(seconds=30))
    row = _load(applied_migrations, row_id)
    assert row["status"] == "sent"
    assert row["sent_at"] == NOW + timedelta(seconds=30)
    assert row["last_error"] is None


def test_mark_retry_keeps_pending_sets_fields(applied_migrations):
    """S2: mark_retry keeps the row pending and sets attempts/time/error."""
    row_id = _insert(applied_migrations, now=NOW)
    next_at = NOW + timedelta(seconds=120)

    outbox.mark_retry(
        applied_migrations,
        row_id,
        attempts=2,
        next_attempt_at=next_at,
        last_error="temporary failure",
    )
    row = _load(applied_migrations, row_id)
    assert row["status"] == "pending"
    assert row["attempts"] == 2
    assert row["next_attempt_at"] == next_at
    assert row["last_error"] == "temporary failure"


def test_mark_failed_sets_status_failed(applied_migrations):
    """S2: mark_failed → status failed with the (already masked) last_error."""
    row_id = _insert(applied_migrations, now=NOW)

    outbox.mark_failed(applied_migrations, row_id, last_error="rejected")
    row = _load(applied_migrations, row_id)
    assert row["status"] == "failed"
    assert row["last_error"] == "rejected"


def test_mark_retry_noop_on_sent_row(applied_migrations):
    """Guard: mark_retry cannot regress a row an overlapping process already sent."""
    row_id = _insert(applied_migrations, now=NOW)
    outbox.mark_sent(applied_migrations, row_id, sent_at=NOW + timedelta(seconds=1))

    outbox.mark_retry(
        applied_migrations,
        row_id,
        attempts=1,
        next_attempt_at=NOW + timedelta(seconds=60),
        last_error="late temporary failure",
    )

    row = _load(applied_migrations, row_id)
    assert row["status"] == "sent"
    assert row["attempts"] == 0
    assert row["last_error"] is None
    assert row["sent_at"] == NOW + timedelta(seconds=1)


def test_mark_failed_noop_on_sent_row(applied_migrations):
    """Guard: mark_failed cannot overwrite a row an overlapping process already sent."""
    row_id = _insert(applied_migrations, now=NOW)
    outbox.mark_sent(applied_migrations, row_id, sent_at=NOW + timedelta(seconds=1))

    outbox.mark_failed(applied_migrations, row_id, last_error="rejected after all")

    row = _load(applied_migrations, row_id)
    assert row["status"] == "sent"
    assert row["last_error"] is None


# ------------------------------------------------------------ re_enqueue_pending (S-025 S1)


@pytest.mark.req("P-ADR-004")
def test_re_enqueue_pending_resets_only_pending_rows_of_channel(applied_migrations):
    google_id = _insert(applied_migrations, channel="google_calendar", idempotency_key="gc-1")
    email_id = _insert(applied_migrations, channel="email", idempotency_key="em-1")
    failed_id = _insert(applied_migrations, channel="google_calendar", idempotency_key="gc-2")

    outbox.mark_retry(
        applied_migrations,
        google_id,
        attempts=5,
        next_attempt_at=NOW + timedelta(hours=1),
        last_error="revoked grant",
    )
    outbox.mark_retry(
        applied_migrations,
        email_id,
        attempts=2,
        next_attempt_at=NOW + timedelta(hours=2),
        last_error="transient failure",
    )
    outbox.mark_failed(applied_migrations, failed_id, last_error="exhausted")

    count = outbox.re_enqueue_pending(applied_migrations, channel="google_calendar", now=NOW)

    assert count == 1  # only the still-pending google_calendar row (gc-1)

    google_row = _load(applied_migrations, google_id)
    assert google_row["status"] == "pending"
    assert google_row["attempts"] == 0
    assert google_row["next_attempt_at"] == NOW
    assert google_row["last_error"] is None

    # A pending row on another channel is untouched.
    email_row = _load(applied_migrations, email_id)
    assert email_row["status"] == "pending"
    assert email_row["attempts"] == 2
    assert email_row["next_attempt_at"] == NOW + timedelta(hours=2)
    assert email_row["last_error"] == "transient failure"

    # A failed row is never resurrected, whatever its channel.
    failed_row = _load(applied_migrations, failed_id)
    assert failed_row["status"] == "failed"
    assert failed_row["attempts"] == 0


def test_re_enqueue_pending_returns_zero_when_nothing_matches(applied_migrations):
    assert outbox.re_enqueue_pending(applied_migrations, channel="google_calendar", now=NOW) == 0


def test_mark_retry_noop_on_failed_row(applied_migrations):
    """Guard: mark_retry cannot resurrect a row an overlapping run already failed."""
    row_id = _insert(applied_migrations, now=NOW)
    outbox.mark_failed(applied_migrations, row_id, last_error="rejected")

    outbox.mark_retry(
        applied_migrations,
        row_id,
        attempts=5,
        next_attempt_at=NOW + timedelta(seconds=60),
        last_error="late temporary failure",
    )

    row = _load(applied_migrations, row_id)
    assert row["status"] == "failed"
    assert row["attempts"] == 0
    assert row["last_error"] == "rejected"
