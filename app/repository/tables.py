"""SQLAlchemy Core schema for the repository layer (P-ADR-005 / persistence.yaml).

The six canonical tables mirror ``specs/architecture/persistence.yaml`` column-for-column
and type-for-type (proved by ``tests/test_migrations.py``); ``outbox`` is the P-ADR-004
platform infrastructure table, not a canonical entity. Times are ``timestamptz`` and
stored in UTC (R-SRC-6); derived fields such as ``Appointment.reminder_due_time`` are
never stored, so they have no column here. ``settings`` is a single-row table with no
surrogate key. The INV-1 partial unique index on ``appointments.start_time WHERE
status = 'Booked'`` enforces one Booked appointment per slot (R-RULE-5); migration 0005 adds
the exclusion constraint on ``tstzrange(start_time, end_time)`` so Booked appointments cannot
overlap (R-RULE-3), which a same-start index alone cannot prevent for 45/60-minute slots.

Only the repository imports the database libraries (P-ADR-006 rule 4).
"""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

metadata = sa.MetaData()

appointments = sa.Table(
    "appointments",
    metadata,
    sa.Column("reference", sa.Text, primary_key=True),
    sa.Column("start_time", sa.DateTime(timezone=True), nullable=False),
    sa.Column("end_time", sa.DateTime(timezone=True), nullable=False),
    sa.Column("status", sa.Text, nullable=False),
    sa.Column("customer_name", sa.Text, nullable=False),
    sa.Column("customer_email", sa.Text, nullable=False),
    sa.Column("customer_phone", sa.Text, nullable=True),
    sa.Column("note", sa.Text, nullable=True),
    sa.Column("reminder_choice", sa.Text, nullable=False),
    sa.Column("reminder_status", sa.Text, nullable=False),
    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("google_event_id", sa.Text, nullable=True),
    sa.Column("google_sync_status", sa.Text, nullable=False),
    sa.Column("flagged", sa.Boolean, nullable=False),
)

email_log = sa.Table(
    "email_log",
    metadata,
    sa.Column("id", sa.BigInteger, sa.Identity(), primary_key=True),
    sa.Column("appointment_reference", sa.Text, nullable=True),
    sa.Column("type", sa.Text, nullable=False),
    sa.Column("recipient", sa.Text, nullable=False),
    sa.Column("scheduled_time", sa.DateTime(timezone=True), nullable=False),
    sa.Column("sent_time", sa.DateTime(timezone=True), nullable=True),
    sa.Column("status", sa.Text, nullable=False),
    sa.Column("attempts", sa.Integer, nullable=False),
    sa.Column("trace_id", sa.Text, nullable=True),
)

settings = sa.Table(
    "settings",
    metadata,
    sa.Column("business_timezone", sa.Text, nullable=False),
    sa.Column("slot_length_minutes", sa.Integer, nullable=False),
    sa.Column("business_phone", sa.Text, nullable=False),
    sa.Column("business_address", sa.Text, nullable=False),
    sa.Column("owner_notification_email", sa.Text, nullable=False),
)

owner_account = sa.Table(
    "owner_account",
    metadata,
    sa.Column("email", sa.Text, primary_key=True),
    sa.Column("password_hash", sa.Text, nullable=False),
    sa.Column("totp_secret", sa.Text, nullable=False),
    sa.Column("failed_login_count", sa.Integer, nullable=False),
    sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True),
)

google_connection = sa.Table(
    "google_connection",
    metadata,
    sa.Column("calendar_id", sa.Text, primary_key=True),
    sa.Column("oauth_refresh_token", sa.Text, nullable=True),
    sa.Column("connection_status", sa.Text, nullable=False),
)

audit_log = sa.Table(
    "audit_log",
    metadata,
    sa.Column("id", sa.BigInteger, sa.Identity(), primary_key=True),
    sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("actor_email", sa.Text, nullable=False),
    sa.Column("event_type", sa.Text, nullable=False),
    sa.Column("detail", sa.Text, nullable=True),
    sa.Column("trace_id", sa.Text, nullable=True),
)

# P-ADR-004 outbox: platform infrastructure, not a canonical entity (persistence.yaml).
# Rows are written in the domain transaction and drained (immediately, then by the
# retry job) after commit; trace_id is carried on every row for P-ADR-007/X1.
outbox = sa.Table(
    "outbox",
    metadata,
    sa.Column("id", sa.BigInteger, sa.Identity(), primary_key=True),
    sa.Column("channel", sa.Text, nullable=False),
    sa.Column("idempotency_key", sa.Text, nullable=False),
    sa.Column("status", sa.Text, nullable=False),
    sa.Column("trace_id", sa.Text, nullable=False),
    sa.Column("attempts", sa.Integer, nullable=False),
    sa.Column("max_attempts", sa.Integer, nullable=False),
    sa.Column("base_delay_seconds", sa.Integer, nullable=False),
    sa.Column("cap_delay_seconds", sa.Integer, nullable=False),
    sa.Column("payload", JSONB, nullable=False),
    sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
    sa.Column("last_error", sa.Text, nullable=True),
)

# INV-1 (R-RULE-5): exactly one Booked appointment may hold a start time, so a slot is
# unique only while its appointment is Booked; a Cancelled slot may be re-booked.
sa.Index(
    "uq_appointments_start_time_booked",
    appointments.c.start_time,
    unique=True,
    postgresql_where=sa.text("status = 'Booked'"),
)

# The retry job's due-row lookup: pending rows due for (re)send, in next_attempt_at order.
sa.Index(
    "ix_outbox_status_next_attempt_at",
    outbox.c.status,
    outbox.c.next_attempt_at,
)

# X3 server-side sessions (P-ADR-009): platform infrastructure, not a canonical entity.
# The browser holds only the opaque session id; the row stores its SHA-256 hex, the
# account it belongs to, the CSRF token, and the creation/last-seen times for the
# 8-hour idle and 7-day absolute limits.
sessions = sa.Table(
    "sessions",
    metadata,
    sa.Column("id_hash", sa.Text, primary_key=True),
    sa.Column("account_email", sa.Text, nullable=False),
    sa.Column("role", sa.Text, nullable=False),
    sa.Column("csrf_token", sa.Text, nullable=False),
    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
)

# Scheduler heartbeat (X1 / NFR-7): operational platform infrastructure, not a canonical
# entity. One row at the fixed ``id = 1`` whose ``last_beat_at`` the scheduler rewrites
# once per loop so ``/health/ready`` can report the scheduler's last beat.
scheduler_heartbeat = sa.Table(
    "scheduler_heartbeat",
    metadata,
    sa.Column("id", sa.Integer, primary_key=True),
    sa.Column("last_beat_at", sa.DateTime(timezone=True), nullable=False),
)

# Shared busy-time cache (ADR-004 / R-SRC-4): platform infrastructure, not a canonical
# entity. Holds only each busy span's start/end instants plus a freshness stamp and a
# surrogate id — no event titles, ids or other details. The scheduler process's busy-time
# poll writes it and the api process's slot list / Confirm fallback read it, replacing
# the per-process in-memory store so both processes see the same owner busy times.
busy_cache = sa.Table(
    "busy_cache",
    metadata,
    sa.Column("id", sa.BigInteger, sa.Identity(), primary_key=True),
    sa.Column("start_time", sa.DateTime(timezone=True), nullable=False),
    sa.Column("end_time", sa.DateTime(timezone=True), nullable=False),
    sa.Column("stamped_at", sa.DateTime(timezone=True), nullable=False),
)
