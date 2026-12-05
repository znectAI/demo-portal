"""Email-log repository (S2) — record_sent / record_failed / find_by_trace_id / mark_bounced.

AC4 (R-INT-14): every attempt is recorded — failure → ``Failed``, success → ``Sent``,
``attempts`` increments per attempt, ``trace_id`` is set, and there is one row per email
(insert-or-update keyed on ``(type, appointment_reference, scheduled_time)``).

Also this step's own interfaces: the returned canonical ``EmailLog``, the parallel
``record_failed``, ``find_by_trace_id`` and ``mark_bounced`` (hard bounce → ``Failed``).

The DB-backed tests share the session-scoped ``applied_migrations`` fixture; a per-test
fixture empties the email_log table so global queries stay isolated.
"""

from datetime import UTC, datetime, timedelta

import pytest
import sqlalchemy as sa

from app.canonical import EmailLog, EmailLogStatus, EmailLogType
from app.repository import email_log, tables

NOW = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)
SCHEDULED = datetime(2026, 1, 20, 9, 0, tzinfo=UTC)

TRACE_SENT = "0af7651916cd43dd8448eb211c80319c"  # pragma: allowlist secret
TRACE_FAILED = "4bf92f3577b34da6a3ce929d0e0e4736"  # pragma: allowlist secret


@pytest.fixture(autouse=True)
def _clean_email_log(applied_migrations):
    """Empty the email_log table before each test (global queries need isolation)."""
    with sa.create_engine(applied_migrations).connect() as conn:
        with conn.begin():
            conn.execute(sa.delete(tables.email_log))
    yield


def _record_sent(url: str, *, trace_id: str = TRACE_SENT, now: datetime = NOW, **overrides):
    """Call the repository with a default confirmation record, overridable per test."""
    kwargs = dict(
        type=EmailLogType.CONFIRMATION,
        appointment_reference="APT-0001",
        recipient="jane@example.com",
        scheduled_time=SCHEDULED,
        trace_id=trace_id,
        now=now,
    )
    kwargs.update(overrides)
    return email_log.record_sent(url, **kwargs)


@pytest.mark.req("R-INT-14")
def test_ac4_record_sent_inserts_new_row(applied_migrations):
    result = _record_sent(applied_migrations)

    assert isinstance(result, EmailLog)
    assert result.id is not None
    assert result.type == EmailLogType.CONFIRMATION
    assert result.appointment_reference == "APT-0001"
    assert result.recipient == "jane@example.com"
    assert result.scheduled_time == SCHEDULED
    assert result.status == EmailLogStatus.SENT
    assert result.sent_time == NOW
    assert result.attempts == 1
    assert result.trace_id == TRACE_SENT


@pytest.mark.req("R-INT-14")
def test_ac4_record_failed_marks_failed(applied_migrations):
    result = email_log.record_failed(
        applied_migrations,
        type=EmailLogType.CONFIRMATION,
        appointment_reference="APT-0002",
        recipient="jane@example.com",
        scheduled_time=SCHEDULED,
        trace_id=TRACE_FAILED,
        now=NOW,
    )

    assert isinstance(result, EmailLog)
    assert result.status == EmailLogStatus.FAILED
    assert result.attempts == 1
    assert result.trace_id == TRACE_FAILED
    # A failure never sets sent_time.
    assert result.sent_time is None


@pytest.mark.req("R-INT-14")
def test_ac4_record_upserts_attempts(applied_migrations):
    first = _record_sent(applied_migrations)
    second = _record_sent(applied_migrations)

    # Same natural key -> same row, attempts increments per attempt.
    assert second.id == first.id
    assert first.attempts == 1
    assert second.attempts == 2

    # And exactly one row exists for that key.
    with sa.create_engine(applied_migrations).connect() as conn:
        count = conn.execute(sa.select(sa.func.count()).select_from(tables.email_log)).scalar_one()
    assert count == 1


@pytest.mark.req("R-INT-14")
def test_ac4_record_failed_then_sent_keeps_one_row(applied_migrations):
    failed = email_log.record_failed(
        applied_migrations,
        type=EmailLogType.CONFIRMATION,
        appointment_reference="APT-0003",
        recipient="jane@example.com",
        scheduled_time=SCHEDULED,
        trace_id=TRACE_FAILED,
        now=NOW,
    )
    sent = _record_sent(
        applied_migrations,
        appointment_reference="APT-0003",
        trace_id=TRACE_FAILED,
        now=NOW + timedelta(minutes=1),
    )

    assert sent.id == failed.id
    assert sent.status == EmailLogStatus.SENT
    assert sent.sent_time == NOW + timedelta(minutes=1)
    assert sent.attempts == 2


@pytest.mark.req("R-INT-14")
def test_ac4_record_failed_on_sent_row_keeps_sent_time(applied_migrations):
    sent = _record_sent(applied_migrations, now=NOW)
    failed = email_log.record_failed(
        applied_migrations,
        type=EmailLogType.CONFIRMATION,
        appointment_reference="APT-0001",
        recipient="jane@example.com",
        scheduled_time=SCHEDULED,
        trace_id=TRACE_SENT,
        now=NOW + timedelta(minutes=2),
    )

    assert failed.id == sent.id
    assert failed.status == EmailLogStatus.FAILED
    assert failed.attempts == 2
    # record_failed leaves the earlier success's sent_time intact.
    assert failed.sent_time == NOW


def test_record_distinct_natural_keys_create_distinct_rows(applied_migrations):
    distinct_reference = _record_sent(applied_migrations, appointment_reference="APT-0002")
    distinct_time = _record_sent(applied_migrations, scheduled_time=SCHEDULED + timedelta(hours=1))
    distinct_type = email_log.record_sent(
        applied_migrations,
        type=EmailLogType.REMINDER,
        appointment_reference="APT-0001",
        recipient="jane@example.com",
        scheduled_time=SCHEDULED,
        trace_id=TRACE_SENT,
        now=NOW,
    )
    base = _record_sent(applied_migrations)

    assert len({base.id, distinct_reference.id, distinct_time.id, distinct_type.id}) == 4


@pytest.mark.req("R-INT-14")
def test_ac4_non_appointment_reference_is_null(applied_migrations):
    result = email_log.record_sent(
        applied_migrations,
        type=EmailLogType.DAILY_UPDATE,
        appointment_reference=None,
        recipient="owner@example.com",
        scheduled_time=SCHEDULED,
        trace_id=TRACE_SENT,
        now=NOW,
    )

    assert result.appointment_reference is None
    assert result.type == EmailLogType.DAILY_UPDATE
    assert result.status == EmailLogStatus.SENT


@pytest.mark.req("R-INT-14")
def test_ac4_find_by_trace_id_matches(applied_migrations):
    _record_sent(applied_migrations, trace_id=TRACE_SENT, now=NOW)
    _record_sent(
        applied_migrations,
        appointment_reference="APT-0009",
        scheduled_time=SCHEDULED + timedelta(days=1),
        trace_id=TRACE_SENT,
        now=NOW,
    )
    other = _record_sent(applied_migrations, trace_id=TRACE_FAILED, now=NOW)

    matches = email_log.find_by_trace_id(applied_migrations, TRACE_SENT)
    assert len(matches) == 2
    assert all(m.trace_id == TRACE_SENT for m in matches)
    assert {m.appointment_reference for m in matches} == {"APT-0001", "APT-0009"}

    assert email_log.find_by_trace_id(applied_migrations, "no-such-trace") == []

    only_other = email_log.find_by_trace_id(applied_migrations, TRACE_FAILED)
    assert [m.id for m in only_other] == [other.id]


@pytest.mark.req("R-INT-12")
def test_mark_bounced_sets_failed(applied_migrations):
    sent = _record_sent(applied_migrations)

    email_log.mark_bounced(applied_migrations, sent.id)

    after = email_log.find_by_trace_id(applied_migrations, TRACE_SENT)
    assert len(after) == 1
    assert after[0].id == sent.id
    assert after[0].status == EmailLogStatus.FAILED
