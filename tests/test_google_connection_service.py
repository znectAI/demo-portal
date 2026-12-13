"""Google-connection revocation service (S-025 S2).

Covers ``app.service.google_connection.mark_revoked`` (flip a connected row to revoked and
enqueue exactly one reconnect-alert email) and ``re_enqueue_pending_google_events`` (reset the
still-pending ``google_calendar`` outbox rows so the sync handler recreates them after a
reconnect), against the migrated Postgres schema.
"""

from datetime import UTC, datetime, timedelta

import pytest
import sqlalchemy as sa
from app.service.google_connection import (
    mark_revoked,
    re_enqueue_pending_google_events,
)

from app.canonical.enums import GoogleConnectionStatus
from app.observability import new_trace
from app.repository import db, outbox, tables
from app.repository import google_connection as google_connection_repo

NOW = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)
OWNER_EMAIL = "owner@example.com"
TRACE_ALERT = "0af7651916cd43dd8448eb211c80319c"  # pragma: allowlist secret

# Neutral placeholder, never a credential (the connection row's stored value is opaque).
_STORED_OAUTH = "opaque-oauth-value"


@pytest.fixture(autouse=True)
def _clean(applied_migrations):
    with sa.create_engine(applied_migrations).connect() as conn:
        with conn.begin():
            conn.execute(sa.delete(tables.outbox))
            conn.execute(sa.delete(tables.google_connection))
            conn.execute(sa.delete(tables.settings))
    yield


def _seed_connected(
    url: str, *, status: GoogleConnectionStatus = GoogleConnectionStatus.CONNECTED
) -> None:
    with db.transaction(url) as conn:
        google_connection_repo.upsert_google_connection(
            conn,
            calendar_id="primary",
            oauth_refresh_token=_STORED_OAUTH,
            connection_status=status,
        )


def _seed_settings(url: str, *, notification_email: str) -> None:
    with db.transaction(url) as conn:
        conn.execute(
            sa.insert(tables.settings).values(
                business_timezone="Europe/Amsterdam",
                slot_length_minutes=30,
                business_phone="01234 567890",
                business_address="1 Main Street",
                owner_notification_email=notification_email,
            )
        )


def _connection_status(url: str) -> str | None:
    with sa.create_engine(url).connect() as conn:
        row = conn.execute(sa.select(tables.google_connection.c.connection_status)).first()
    return None if row is None else row[0]


def _email_rows(url: str) -> list[dict]:
    with sa.create_engine(url).connect() as conn:
        return [
            dict(row)
            for row in conn.execute(
                sa.select(tables.outbox).where(tables.outbox.c.channel == "email")
            ).mappings()
        ]


def _load_outbox(url: str, row_id: int) -> dict:
    with sa.create_engine(url).connect() as conn:
        return dict(
            conn.execute(
                sa.select(tables.outbox).where(tables.outbox.c.id == row_id)
            )
            .mappings()
            .one()
        )


@pytest.mark.req("UC-004.AC2")
def test_mark_revoked_flips_status_and_enqueues_one_alert(applied_migrations):
    _seed_connected(applied_migrations)
    _seed_settings(applied_migrations, notification_email=OWNER_EMAIL)

    changed = mark_revoked(applied_migrations, now=NOW, trace_id=TRACE_ALERT)

    assert changed is True
    assert _connection_status(applied_migrations) == "revoked"

    rows = _email_rows(applied_migrations)
    assert len(rows) == 1
    assert rows[0]["idempotency_key"] == f"alert:google-connection:{TRACE_ALERT}"
    assert rows[0]["max_attempts"] == 4
    assert rows[0]["status"] == "pending"
    payload = rows[0]["payload"]
    assert payload["type"] == "alert"
    assert payload["recipient"] == OWNER_EMAIL
    assert payload["email"]["to"] == OWNER_EMAIL
    assert payload["email"]["subject"] == "Reconnect your Google Calendar"
    assert TRACE_ALERT in payload["email"]["text_body"]


@pytest.mark.req("UC-004.AC2")
def test_mark_revoked_second_call_is_noop(applied_migrations):
    _seed_connected(applied_migrations)
    _seed_settings(applied_migrations, notification_email=OWNER_EMAIL)

    assert mark_revoked(applied_migrations, now=NOW, trace_id=TRACE_ALERT) is True
    assert mark_revoked(applied_migrations, now=NOW, trace_id=TRACE_ALERT) is False

    assert len(_email_rows(applied_migrations)) == 1


@pytest.mark.req("UC-004.AC2")
def test_mark_revoked_without_notification_email_still_flips_status(applied_migrations):
    _seed_connected(applied_migrations)
    _seed_settings(applied_migrations, notification_email="")

    changed = mark_revoked(applied_migrations, now=NOW, trace_id=TRACE_ALERT)

    assert changed is True
    assert _connection_status(applied_migrations) == "revoked"
    assert _email_rows(applied_migrations) == []


def test_mark_revoked_no_settings_row_still_flips_status(applied_migrations):
    _seed_connected(applied_migrations)
    # No settings row at all.

    changed = mark_revoked(applied_migrations, now=NOW, trace_id=TRACE_ALERT)

    assert changed is True
    assert _connection_status(applied_migrations) == "revoked"
    assert _email_rows(applied_migrations) == []


@pytest.mark.parametrize(
    "status", [GoogleConnectionStatus.REVOKED, GoogleConnectionStatus.EXPIRED]
)
def test_mark_revoked_already_revoked_or_expired_returns_false(applied_migrations, status):
    _seed_connected(applied_migrations, status=status)
    _seed_settings(applied_migrations, notification_email=OWNER_EMAIL)

    assert mark_revoked(applied_migrations, now=NOW, trace_id=TRACE_ALERT) is False
    assert _connection_status(applied_migrations) == status.value
    assert _email_rows(applied_migrations) == []


def test_mark_revoked_never_connected_returns_false(applied_migrations):
    _seed_settings(applied_migrations, notification_email=OWNER_EMAIL)

    assert mark_revoked(applied_migrations, now=NOW, trace_id=TRACE_ALERT) is False
    assert _email_rows(applied_migrations) == []


def test_re_enqueue_pending_google_events_resets_only_pending_rows(applied_migrations):
    with db.transaction(applied_migrations) as conn:
        new_trace(TRACE_ALERT)
        google_id = outbox.insert(
            conn,
            channel="google_calendar",
            idempotency_key="APT-0001",
            payload={"calendar_id": "primary", "event": {"summary": "Appointment"}},
            retry=outbox.RetryPolicy(max_attempts=50),
            now=NOW,
        )
        email_id = outbox.insert(
            conn,
            channel="email",
            idempotency_key="confirmation:APT-0001",
            payload={"type": "confirmation"},
            retry=outbox.RetryPolicy(max_attempts=50),
            now=NOW,
        )

    outbox.mark_retry(
        applied_migrations,
        google_id,
        attempts=3,
        next_attempt_at=NOW + timedelta(hours=2),
        last_error="temporary failure",
    )
    outbox.mark_retry(
        applied_migrations,
        email_id,
        attempts=1,
        next_attempt_at=NOW + timedelta(hours=1),
        last_error="temporary failure",
    )

    count = re_enqueue_pending_google_events(applied_migrations, now=NOW)

    assert count == 1

    google_row = _load_outbox(applied_migrations, google_id)
    assert google_row["status"] == "pending"
    assert google_row["attempts"] == 0
    assert google_row["next_attempt_at"] == NOW
    assert google_row["last_error"] is None

    email_row = _load_outbox(applied_migrations, email_id)
    assert email_row["status"] == "pending"
    assert email_row["attempts"] == 1
    assert email_row["next_attempt_at"] == NOW + timedelta(hours=1)