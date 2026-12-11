"""Google Calendar connect service (S2).

Covers ``app/service/google_connect.connect_google_calendar``: it encrypts the refresh
token with ``secret_crypto`` (Fernet), upserts one ``google_connection`` row with
``calendar_id="primary"`` and ``connection_status="connected"``, and returns the canonical
model. AC2: the stored token is not the value Google returned and ``decrypt_secret``
round-trips it; running the connect again replaces the row rather than adding a second.
"""

import base64
import secrets

import pytest
import sqlalchemy as sa
from app.service.google_connect import connect_google_calendar

from app.canonical.enums import GoogleConnectionStatus
from app.repository import tables
from app.repository.owner_settings import load_google_connection
from app.service import secret_crypto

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
