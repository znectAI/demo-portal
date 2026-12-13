"""Google Calendar connect service (S2).

Covers ``app/service/google_connect.connect_google_calendar``: it encrypts the refresh
token with ``secret_crypto`` (Fernet), upserts one ``google_connection`` row with
``calendar_id="primary"`` and ``connection_status="connected"``, and returns the canonical
model. AC2: the stored token is not the value Google returned and ``decrypt_secret``
round-trips it; running the connect again replaces the row rather than adding a second.
"""

import base64
import secrets
from datetime import UTC, datetime, timedelta

import pytest
import sqlalchemy as sa

from app.canonical.enums import GoogleConnectionStatus
from app.repository import outbox as outbox_repo
from app.repository import tables
from app.repository.owner_settings import load_google_connection
from app.service import secret_crypto
from app.service.google_connect import connect_google_calendar

# Neutral placeholders: the refresh token Google returns on the first connect and on a
# reconnect. Defined once and referenced, never as literals next to a token keyword.
_PLAIN_REFRESH = "google-returned-refresh-value"
_PLAIN_RECONNECT = "google-returned-reconnect-value"


def _key() -> str:
    return base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()


@pytest.fixture(autouse=True)
def _empty_google_connection(applied_migrations):
    with sa.create_engine(applied_migrations).connect() as conn:
        with conn.begin():
            conn.execute(sa.delete(tables.google_connection))
    yield


def _count(url: str) -> int:
    with sa.create_engine(url).connect() as conn:
        return conn.execute(
            sa.select(sa.func.count()).select_from(tables.google_connection)
        ).scalar_one()


@pytest.mark.req("ADR-001")
def test_connect_service_encrypts_and_upserts(applied_migrations):
    key = _key()
    result = connect_google_calendar(
        applied_migrations, key, refresh_token=_PLAIN_REFRESH, calendar_id="primary"
    )

    assert result.calendar_id == "primary"
    assert result.connection_status == GoogleConnectionStatus.CONNECTED
    # Encrypted at rest: the model carries the Fernet token, not Google's plaintext.
    assert result.oauth_refresh_token is not None
    assert result.oauth_refresh_token != _PLAIN_REFRESH
    assert secret_crypto.decrypt_secret(key, result.oauth_refresh_token) == _PLAIN_REFRESH

    with sa.create_engine(applied_migrations).connect() as conn:
        stored = load_google_connection(conn)
    assert stored is not None
    assert stored.calendar_id == "primary"
    assert stored.connection_status == GoogleConnectionStatus.CONNECTED
    assert stored.oauth_refresh_token == result.oauth_refresh_token
    assert secret_crypto.decrypt_secret(key, stored.oauth_refresh_token) == _PLAIN_REFRESH


@pytest.mark.req("ADR-001")
def test_reconnect_replaces_the_row(applied_migrations):
    key = _key()
    connect_google_calendar(applied_migrations, key, refresh_token=_PLAIN_REFRESH)
    connect_google_calendar(applied_migrations, key, refresh_token=_PLAIN_RECONNECT)

    assert _count(applied_migrations) == 1

    with sa.create_engine(applied_migrations).connect() as conn:
        stored = load_google_connection(conn)
    assert stored is not None
    assert stored.calendar_id == "primary"
    assert stored.connection_status == GoogleConnectionStatus.CONNECTED
    assert stored.oauth_refresh_token != _PLAIN_RECONNECT
    assert secret_crypto.decrypt_secret(key, stored.oauth_refresh_token) == _PLAIN_RECONNECT


# ----------------------------------------------------------- reconnect re-enqueue (S-025 S3)


def _load_outbox(url: str, row_id: int) -> dict:
    with sa.create_engine(url).connect() as conn:
        return dict(
            conn.execute(sa.select(tables.outbox).where(tables.outbox.c.id == row_id))
            .mappings()
            .one()
        )


@pytest.mark.req("UC-004.AC2")
def test_connect_re_enqueues_pending_google_rows(applied_migrations):
    key = _key()
    now = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)

    # Seed a still-pending google_calendar row mid-retry, plus a failed google row and a
    # pending email row that the reconnect must leave untouched.
    with sa.create_engine(applied_migrations).connect() as conn:
        with conn.begin():
            conn.execute(sa.delete(tables.outbox))
    with sa.create_engine(applied_migrations).connect() as conn:
        with conn.begin():
            google_id = outbox_repo.insert(
                conn,
                channel="google_calendar",
                idempotency_key="APT-0001",
                payload={"calendar_id": "primary", "event": {"summary": "Appointment"}},
                retry=outbox_repo.RetryPolicy(max_attempts=50),
                now=now,
            )
            failed_id = outbox_repo.insert(
                conn,
                channel="google_calendar",
                idempotency_key="APT-0002",
                payload={"calendar_id": "primary", "event": {"summary": "Appointment"}},
                retry=outbox_repo.RetryPolicy(max_attempts=50),
                now=now,
            )
            email_id = outbox_repo.insert(
                conn,
                channel="email",
                idempotency_key="confirmation:APT-0001",
                payload={"type": "confirmation"},
                retry=outbox_repo.RetryPolicy(max_attempts=50),
                now=now,
            )
    outbox_repo.mark_retry(
        applied_migrations,
        google_id,
        attempts=4,
        next_attempt_at=now + timedelta(hours=3),
        last_error="revoked grant",
    )
    outbox_repo.mark_failed(applied_migrations, failed_id, last_error="exhausted")
    outbox_repo.mark_retry(
        applied_migrations,
        email_id,
        attempts=2,
        next_attempt_at=now + timedelta(hours=1),
        last_error="transient failure",
    )

    connect_google_calendar(applied_migrations, key, refresh_token=_PLAIN_RECONNECT, now=now)

    google_row = _load_outbox(applied_migrations, google_id)
    assert google_row["status"] == "pending"
    assert google_row["attempts"] == 0
    assert google_row["next_attempt_at"] == now
    assert google_row["last_error"] is None

    # A failed row (exhausted its window) stays failed; another channel stays untouched.
    assert _load_outbox(applied_migrations, failed_id)["status"] == "failed"
    email_row = _load_outbox(applied_migrations, email_id)
    assert email_row["status"] == "pending"
    assert email_row["attempts"] == 2
