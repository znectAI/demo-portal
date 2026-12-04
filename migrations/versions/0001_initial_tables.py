"""initial tables

Revision ID: 0001
Revises:
Create Date: 2026-12-04

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "appointments",
        sa.Column("reference", sa.Text(), primary_key=True),
        sa.Column("start_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("end_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("customer_name", sa.Text(), nullable=False),
        sa.Column("customer_email", sa.Text(), nullable=False),
        sa.Column("customer_phone", sa.Text(), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("reminder_choice", sa.Text(), nullable=False),
        sa.Column("reminder_status", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("google_event_id", sa.Text(), nullable=True),
        sa.Column("google_sync_status", sa.Text(), nullable=False),
        sa.Column("flagged", sa.Boolean(), nullable=False),
    )

    op.create_table(
        "email_log",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("appointment_reference", sa.Text(), nullable=True),
        sa.Column("type", sa.Text(), nullable=False),
        sa.Column("recipient", sa.Text(), nullable=False),
        sa.Column("scheduled_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("sent_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("trace_id", sa.Text(), nullable=True),
    )

    op.create_table(
        "settings",
        sa.Column("business_timezone", sa.Text(), nullable=False),
        sa.Column("slot_length_minutes", sa.Integer(), nullable=False),
        sa.Column("business_phone", sa.Text(), nullable=False),
        sa.Column("business_address", sa.Text(), nullable=False),
        sa.Column("owner_notification_email", sa.Text(), nullable=False),
    )

    op.create_table(
        "owner_account",
        sa.Column("email", sa.Text(), primary_key=True),
        sa.Column("password_hash", sa.Text(), nullable=False),
        sa.Column("totp_secret", sa.Text(), nullable=False),
        sa.Column("failed_login_count", sa.Integer(), nullable=False),
        sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True),
    )

    op.create_table(
        "google_connection",
        sa.Column("calendar_id", sa.Text(), primary_key=True),
        sa.Column("oauth_refresh_token", sa.Text(), nullable=True),
        sa.Column("connection_status", sa.Text(), nullable=False),
    )

    op.create_table(
        "audit_log",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("actor_email", sa.Text(), nullable=False),
        sa.Column("event_type", sa.Text(), nullable=False),
        sa.Column("detail", sa.Text(), nullable=True),
        sa.Column("trace_id", sa.Text(), nullable=True),
    )

    # INV-1 (R-RULE-5): a slot is unique only while it is Booked, so a cancelled slot may
    # be re-booked. This is the INV-1 database-side constraint.
    op.create_index(
        "uq_appointments_start_time_booked",
        "appointments",
        ["start_time"],
        unique=True,
        postgresql_where=sa.text("status = 'Booked'"),
    )


def downgrade() -> None:
    op.drop_index("uq_appointments_start_time_booked", table_name="appointments")
    op.drop_table("audit_log")
    op.drop_table("google_connection")
    op.drop_table("owner_account")
    op.drop_table("settings")
    op.drop_table("email_log")
    op.drop_table("appointments")
