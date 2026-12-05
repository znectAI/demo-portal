"""SQLAlchemy Core schema for the repository layer (P-ADR-005 / persistence.yaml).

The six tables mirror ``specs/architecture/persistence.yaml`` column-for-column and
type-for-type (proved by ``tests/test_migrations.py``). Times are ``timestamptz`` and
stored in UTC (R-SRC-6); derived fields such as ``Appointment.reminder_due_time`` are
never stored, so they have no column here. ``settings`` is a single-row table with no
surrogate key. The INV-1 partial unique index on ``appointments.start_time WHERE
status = 'Booked'`` enforces one Booked appointment per slot (R-RULE-5).

Only the repository imports the database libraries (P-ADR-006 rule 4).
"""

import sqlalchemy as sa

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

# INV-1 (R-RULE-5): exactly one Booked appointment may hold a start time, so a slot is
# unique only while its appointment is Booked; a Cancelled slot may be re-booked.
sa.Index(
    "uq_appointments_start_time_booked",
    appointments.c.start_time,
    unique=True,
    postgresql_where=sa.text("status = 'Booked'"),
)
