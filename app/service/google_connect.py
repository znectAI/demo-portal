"""Google Calendar connect service (S-014): encrypt and persist the refresh token.

``connect_google_calendar`` is the write half of the OAuth 2.0 connect flow: it encrypts
Google's refresh token with ``secret_crypto`` (Fernet, P-ADR-009 / ADR-001), upserts one
``google_connection`` row with ``calendar_id="primary"`` and ``connection_status``
``connected``, and returns the canonical model carrying the encrypted token. A reconnect
replaces the same row rather than adding a second (AC2). The service never imports the
database libraries (P-ADR-006 rule 4).
"""

from datetime import UTC, datetime

from app.canonical.enums import GoogleConnectionStatus
from app.canonical.models import GoogleConnection
from app.repository import db
from app.repository import google_connection as google_connection_repo
from app.service import secret_crypto
from app.service.google_connection import re_enqueue_pending_google_events


def connect_google_calendar(
    database_url: str,
    encryption_key: str,
    *,
    refresh_token: str,
    calendar_id: str = "primary",
    now: datetime | None = None,
) -> GoogleConnection:
    """Encrypt and persist the Google refresh token; return the canonical connection.

    The stored value is the Fernet token, never Google's plaintext (R-SEC-1 / ADR-001):
    ``decrypt_secret`` round-trips the token the repository holds back to the value
    Google returned. The upsert keeps a single ``calendar_id`` row across reconnects.
    After the upsert to ``connected`` the still-``pending`` ``google_calendar`` rows are
    reset to due-now (S-025/S-014) so the next drain creates their events.
    """
    encrypted = secret_crypto.encrypt_secret(encryption_key, refresh_token)
    with db.transaction(database_url) as conn:
        google_connection_repo.upsert_google_connection(
            conn,
            calendar_id=calendar_id,
            oauth_refresh_token=encrypted,
            connection_status=GoogleConnectionStatus.CONNECTED,
        )
    re_enqueue_pending_google_events(database_url, now or datetime.now(UTC))
    return GoogleConnection(
        calendar_id=calendar_id,
        oauth_refresh_token=encrypted,
        connection_status=GoogleConnectionStatus.CONNECTED,
    )
