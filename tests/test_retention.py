"""Retention and anonymisation jobs (S-021) — the X4 / ADR-002 retention rules.

Covers the repository interface ``app.repository.retention`` (``REMOVED``,
``RetentionRule``, ``RETENTION_RULES``, ``apply_rule``, ``anonymise_appointments``)
and the P7 job ``app.jobs.retention`` (``RetentionRun`` and ``run``), against the
four retention lines in ``specs/architecture/persistence.yaml``:

- appointments anonymised 12 months after ``start_time`` (name/email → ``"[removed]"``,
  phone/note → ``NULL``; reference, times and status kept) — AC1, AC5.
- email_log deleted 90 days after ``scheduled_time`` — AC2.
- audit_log deleted 12 months after ``occurred_at`` — AC3.
- outbox sent/failed deleted 90 days after ``created_at``, pending kept — AC4.
- the shared S-023 anonymise routine cannot drift from the job's transform — AC5.
- the job is idempotent at a fixed ``now`` and starts its own trace — AC6, AC7.

DB-backed tests share ``applied_migrations`` and empty the four tables per test so
the global ``apply_rule``/``run`` queries stay isolated. Tagged only with ``X4``,
``P7`` and ``ADR-002`` (spec_check rejects ``R-…`` and ``CR-…`` ids, and no UC-007
criterion is delivered here).
"""

import json
import logging
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import sqlalchemy as sa
import yaml

from app.jobs import retention as jobs
from app.observability import JsonFormatter, current_trace_id, new_trace
from app.repository import retention, tables

NOW = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)

# "Over 12 months ago" / "within the period" split points, safely away from the
# strict `< now - period` boundaries the rules use.
APPOINTMENTS_OLD = NOW - timedelta(days=365) - timedelta(days=1)
APPOINTMENTS_YOUNG = NOW - timedelta(days=30)
EMAIL_OLD = NOW - timedelta(days=90) - timedelta(days=1)
EMAIL_YOUNG = NOW - timedelta(days=1)
AUDIT_OLD = NOW - timedelta(days=365) - timedelta(days=1)
AUDIT_YOUNG = NOW - timedelta(days=1)
OUTBOX_OLD = NOW - timedelta(days=90) - timedelta(days=1)
OUTBOX_YOUNG = NOW - timedelta(days=1)

HEX32 = re.compile(r"^[0-9a-f]{32}$")
AMBIENT_TRACE = "0af7651916cd43dd8448eb211c80319c"  # pragma: allowlist secret

# Table name -> persistence.yaml section, for the rule/design agreement test.
_RETAINED_TABLES = {
    "appointments": "tables",
    "email_log": "tables",
    "audit_log": "tables",
    "outbox": "platform_tables",
}


@pytest.fixture(autouse=True)
def _clean_retention_tables(applied_migrations):
    """Empty every table the retention rules touch, so global queries stay isolated."""
    with sa.create_engine(applied_migrations).connect() as conn:
        with conn.begin():
            conn.execute(sa.delete(tables.outbox))
            conn.execute(sa.delete(tables.email_log))
            conn.execute(sa.delete(tables.audit_log))
            conn.execute(sa.delete(tables.appointments))
    yield


def _rule(table: str) -> retention.RetentionRule:
    """The retention rule for ``table`` (matches persistence.yaml's table order)."""
    return next(rule for rule in retention.RETENTION_RULES if rule.table == table)


def _insert_appointment(
    url: str,
    reference: str,
    start_time: datetime,
    *,
    name: str = "Retention Customer",
    email: str = "old@example.com",
    phone: str | None = None,
    note: str | None = None,
) -> None:
    with sa.create_engine(url).connect() as conn:
        with conn.begin():
            conn.execute(
                sa.insert(tables.appointments).values(
                    reference=reference,
                    start_time=start_time,
                    end_time=start_time + timedelta(minutes=30),
                    status="Booked",
                    customer_name=name,
                    customer_email=email,
                    customer_phone=phone,
                    note=note,
                    reminder_choice="15_min",
                    reminder_status="Pending",
                    created_at=start_time - timedelta(days=1),
                    google_event_id=None,
                    google_sync_status="Pending",
                    flagged=False,
                )
            )


def _insert_email_log(
    url: str,
    scheduled_time: datetime,
    *,
    recipient: str = "jane@example.com",
) -> int:
    with sa.create_engine(url).connect() as conn:
        with conn.begin():
            result = conn.execute(
                sa.insert(tables.email_log)
                .values(
                    appointment_reference=None,
                    type="confirmation",
                    recipient=recipient,
                    scheduled_time=scheduled_time,
                    sent_time=scheduled_time + timedelta(seconds=1),
                    status="Sent",
                    attempts=1,
                    trace_id=None,
                )
                .returning(tables.email_log.c.id)
            )
            return result.scalar_one()


def _insert_audit_log(
    url: str,
    occurred_at: datetime,
    *,
    actor_email: str = "owner@example.com",
    event_type: str = "login",
) -> int:
    with sa.create_engine(url).connect() as conn:
        with conn.begin():
            result = conn.execute(
                sa.insert(tables.audit_log)
                .values(
                    occurred_at=occurred_at,
                    actor_email=actor_email,
                    event_type=event_type,
                    detail=None,
                    trace_id=None,
                )
                .returning(tables.audit_log.c.id)
            )
            return result.scalar_one()


def _insert_outbox(url: str, status: str, created_at: datetime) -> int:
    with sa.create_engine(url).connect() as conn:
        with conn.begin():
            result = conn.execute(
                sa.insert(tables.outbox)
                .values(
                    channel="email",
                    idempotency_key=f"retention-{status}-{created_at.isoformat()}",
                    status=status,
                    trace_id="trace-retention-outbox",
                    attempts=0,
                    max_attempts=3,
                    base_delay_seconds=60,
                    cap_delay_seconds=1800,
                    payload={"appointment_reference": "APT-RET-0001"},
                    next_attempt_at=created_at,
                    created_at=created_at,
                    sent_at=created_at + timedelta(seconds=1) if status != "pending" else None,
                    last_error=None,
                )
                .returning(tables.outbox.c.id)
            )
            return result.scalar_one()


def _load_appointment(url: str, reference: str) -> dict:
    with sa.create_engine(url).connect() as conn:
        return dict(
            conn.execute(
                sa.select(tables.appointments).where(tables.appointments.c.reference == reference)
            )
            .mappings()
            .one()
        )


def _id_exists(url: str, table: sa.Table, row_id: int) -> bool:
    with sa.create_engine(url).connect() as conn:
        return (
            conn.execute(
                sa.select(sa.func.count()).select_from(table).where(table.c.id == row_id)
            ).scalar_one()
            == 1
        )


def _spec_retention(retention_line: str) -> tuple[str, int]:
    """(kind, period_days) read back from a persistence.yaml ``retention`` line."""
    kind = "anonymise" if "anonymis" in retention_line else "delete"
    if "90 days" in retention_line:
        days = 90
    elif "12 months" in retention_line:
        days = 365
    else:
        raise AssertionError(f"unrecognised retention line: {retention_line!r}")
    return kind, days


def _job_log_lines(text: str) -> list[dict]:
    """The JSON log records the job emitted (layer ``jobs``), ignoring anything else."""
    lines = []
    for raw in text.splitlines():
        raw = raw.strip()
        if not raw:
            continue
        try:
            record = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if record.get("layer") == "jobs":
            lines.append(record)
    return lines


@pytest.mark.req("X4")
def test_appointments_anonymised_after_12_months(applied_migrations):
    """AC1: over 12 months → name/email marker, phone/note NULL, other fields kept."""
    reference = "APT-RET-0001"
    _insert_appointment(
        applied_migrations,
        reference,
        APPOINTMENTS_OLD,
        name="Old Name",
        email="old@example.com",
        phone="07123456789",
        note="old note",
    )

    affected = retention.apply_rule(applied_migrations, _rule("appointments"), NOW)

    row = _load_appointment(applied_migrations, reference)
    assert affected == 1
    assert row["customer_name"] == retention.REMOVED
    assert row["customer_email"] == retention.REMOVED
    assert row["customer_phone"] is None
    assert row["note"] is None
    # Reference, times and status are kept for statistics (R-SRC-1).
    assert row["reference"] == reference
    assert row["start_time"] == APPOINTMENTS_OLD
    assert row["end_time"] == APPOINTMENTS_OLD + timedelta(minutes=30)
    assert row["status"] == "Booked"


@pytest.mark.req("X4")
def test_appointments_within_12_months_untouched(applied_migrations):
    """AC1: appointments inside the window keep their personal fields."""
    reference = "APT-RET-0002"
    _insert_appointment(
        applied_migrations,
        reference,
        APPOINTMENTS_YOUNG,
        name="Recent Name",
        email="recent@example.com",
        phone="07999999999",
        note="recent note",
    )

    affected = retention.apply_rule(applied_migrations, _rule("appointments"), NOW)

    row = _load_appointment(applied_migrations, reference)
    assert affected == 0
    assert row["customer_name"] == "Recent Name"
    assert row["customer_email"] == "recent@example.com"
    assert row["customer_phone"] == "07999999999"
    assert row["note"] == "recent note"


@pytest.mark.req("X4")
def test_email_log_deleted_after_90_days(applied_migrations):
    """AC2: email_log rows 90 days past ``scheduled_time`` go, younger rows stay."""
    old_id = _insert_email_log(applied_migrations, EMAIL_OLD)
    young_id = _insert_email_log(applied_migrations, EMAIL_YOUNG)

    affected = retention.apply_rule(applied_migrations, _rule("email_log"), NOW)

    assert affected == 1
    assert not _id_exists(applied_migrations, tables.email_log, old_id)
    assert _id_exists(applied_migrations, tables.email_log, young_id)


@pytest.mark.req("X4")
def test_audit_log_deleted_after_12_months(applied_migrations):
    """AC3: audit_log rows 12 months past ``occurred_at`` go, younger rows stay."""
    old_id = _insert_audit_log(applied_migrations, AUDIT_OLD)
    young_id = _insert_audit_log(applied_migrations, AUDIT_YOUNG)

    affected = retention.apply_rule(applied_migrations, _rule("audit_log"), NOW)

    assert affected == 1
    assert not _id_exists(applied_migrations, tables.audit_log, old_id)
    assert _id_exists(applied_migrations, tables.audit_log, young_id)


@pytest.mark.req("X4")
def test_outbox_sent_and_failed_deleted_pending_kept(applied_migrations):
    """AC4: sent/failed outbox rows over 90 days go; pending of any age is kept."""
    old_sent_id = _insert_outbox(applied_migrations, "sent", OUTBOX_OLD)
    old_failed_id = _insert_outbox(applied_migrations, "failed", OUTBOX_OLD)
    old_pending_id = _insert_outbox(applied_migrations, "pending", OUTBOX_OLD)
    young_sent_id = _insert_outbox(applied_migrations, "sent", OUTBOX_YOUNG)

    affected = retention.apply_rule(applied_migrations, _rule("outbox"), NOW)

    assert affected == 2
    assert not _id_exists(applied_migrations, tables.outbox, old_sent_id)
    assert not _id_exists(applied_migrations, tables.outbox, old_failed_id)
    # Pending of any age is kept until it is sent or fails.
    assert _id_exists(applied_migrations, tables.outbox, old_pending_id)
    # An eligible status still respects the 90-day date filter.
    assert _id_exists(applied_migrations, tables.outbox, young_sent_id)


@pytest.mark.req("X4")
def test_anonymise_by_reference_shares_transform(applied_migrations):
    """AC5: ``anonymise_appointments`` writes the same columns as the 12-month rule."""
    rule = _rule("appointments")
    assert rule.set_columns == {
        "customer_name": retention.REMOVED,
        "customer_email": retention.REMOVED,
        "customer_phone": None,
        "note": None,
    }

    retained_ref = "APT-RET-0011"
    privacy_ref = "APT-RET-0012"
    _insert_appointment(
        applied_migrations,
        retained_ref,
        APPOINTMENTS_OLD,
        name="Job Name",
        email="job@example.com",
        phone="07111111111",
        note="job note",
    )
    # The shared routine is date-agnostic: it anonymises the references it is given.
    _insert_appointment(
        applied_migrations,
        privacy_ref,
        APPOINTMENTS_YOUNG,
        name="Privacy Name",
        email="privacy@example.com",
        phone="07222222222",
        note="privacy note",
    )

    retention.apply_rule(applied_migrations, rule, NOW)
    anonymised = retention.anonymise_appointments(applied_migrations, references=[privacy_ref])

    job_row = _load_appointment(applied_migrations, retained_ref)
    privacy_row = _load_appointment(applied_migrations, privacy_ref)
    assert anonymised == 1
    for row in (job_row, privacy_row):
        assert row["customer_name"] == retention.REMOVED
        assert row["customer_email"] == retention.REMOVED
        assert row["customer_phone"] is None
        assert row["note"] is None
    # Non-personal fields (reference, times, status) survive both paths.
    assert privacy_row["reference"] == privacy_ref
    assert privacy_row["status"] == "Booked"
    assert privacy_row["start_time"] == APPOINTMENTS_YOUNG


@pytest.mark.req("X4")
def test_already_anonymised_not_recounted(applied_migrations):
    """AC5: a row already marked ``"[removed]"`` is not anonymised (or counted) again."""
    reference = "APT-RET-0013"
    _insert_appointment(
        applied_migrations,
        reference,
        APPOINTMENTS_OLD,
        name="Old Name",
        email="already@example.com",
        phone="07333333333",
        note="old note",
    )

    retention.apply_rule(applied_migrations, _rule("appointments"), NOW)

    affected = retention.anonymise_appointments(applied_migrations, references=[reference])

    row = _load_appointment(applied_migrations, reference)
    assert affected == 0
    assert row["customer_email"] == retention.REMOVED
    assert row["customer_name"] == retention.REMOVED


@pytest.mark.req("X4")
@pytest.mark.req("P7")
def test_rerun_at_same_now_is_idempotent(applied_migrations):
    """AC6: two runs at the same ``now`` — the second affects no rows."""
    _insert_appointment(
        applied_migrations,
        "APT-RET-0021",
        APPOINTMENTS_OLD,
        name="Old Name",
        email="old@example.com",
        phone="07444444444",
        note="old note",
    )
    _insert_email_log(applied_migrations, EMAIL_OLD)
    _insert_audit_log(applied_migrations, AUDIT_OLD)
    _insert_outbox(applied_migrations, "sent", OUTBOX_OLD)

    first = jobs.run(applied_migrations, NOW)
    second = jobs.run(applied_migrations, NOW)

    assert first == jobs.RetentionRun(
        appointments_anonymised=1,
        email_log_deleted=1,
        audit_log_deleted=1,
        outbox_deleted=1,
    )
    assert second == jobs.RetentionRun()


@pytest.mark.req("ADR-002")
def test_run_starts_own_trace(applied_migrations):
    """AC7: ``run`` starts its own trace, overriding any ambient one."""
    new_trace(AMBIENT_TRACE)

    jobs.run(applied_migrations, NOW)

    trace = current_trace_id()
    assert HEX32.fullmatch(trace)
    assert trace != AMBIENT_TRACE


@pytest.mark.req("ADR-002")
def test_run_logs_one_job_line_with_counts_and_no_pii(applied_migrations, caplog):
    """AC7: one info ``jobs`` line, per-table counts in the message, no customer PII."""
    caplog.set_level(logging.INFO)
    caplog.handler.setFormatter(JsonFormatter())

    _insert_appointment(
        applied_migrations,
        "APT-RET-0031",
        APPOINTMENTS_OLD,
        name="Retention Customer",
        email="retention@example.com",
        phone="07111111111",
        note="secret note",
    )
    _insert_email_log(applied_migrations, EMAIL_OLD)
    _insert_audit_log(applied_migrations, AUDIT_OLD)
    _insert_outbox(applied_migrations, "sent", OUTBOX_OLD)

    result = jobs.run(applied_migrations, NOW)

    job_lines = _job_log_lines(caplog.text)
    assert result == jobs.RetentionRun(
        appointments_anonymised=1,
        email_log_deleted=1,
        audit_log_deleted=1,
        outbox_deleted=1,
    )
    assert len(job_lines) == 1
    line = job_lines[0]
    assert line["level"] == "info"
    assert HEX32.fullmatch(line["trace_id"])
    for table_name in _RETAINED_TABLES:
        assert table_name in line.get("message", "")
    for pii in ("Retention Customer", "secret note", "retention@example.com", "07111111111"):
        assert pii not in line.get("message", "")
        assert pii not in caplog.text


def test_retention_rules_agree_with_persistence_yaml():
    """AC7: the four rules' table/kind/period equal persistence.yaml's retention lines."""
    repo_root = Path(__file__).resolve().parent.parent
    spec = yaml.safe_load((repo_root / "specs" / "architecture" / "persistence.yaml").read_text())

    spec_rules = {
        table: _spec_retention(spec[section][table]["retention"])
        for table, section in _RETAINED_TABLES.items()
    }
    code_rules = {rule.table: (rule.kind, rule.period.days) for rule in retention.RETENTION_RULES}

    assert code_rules == spec_rules
