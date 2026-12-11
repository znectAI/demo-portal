"""Google Calendar connect/callback BFF routes (S3), plus the story's acceptance criteria.

``GET /ui/api/google-calendar/connect`` 302-redirects to Google's consent screen carrying
the session's CSRF token as ``state`` (503 when unconfigured); ``GET
/ui/api/google-calendar/callback`` exchanges the code, stores the encrypted connection and
302s to ``/owner/google/callback?result=…`` (``connected`` | ``denied`` | ``error``). Both
are owner-only. Google is faked by monkeypatching the injected ``exchange_code`` reference
in ``app.api.google_connect``, so no network is touched in these tests.
"""

import hashlib
from contextlib import contextmanager
from datetime import UTC, datetime
from urllib.parse import parse_qs, urlsplit

import pyotp
import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient

import app.api.google_connect as google_connect_api
from app.config import Settings
from app.integrations import senders
from app.integrations.google_calendar import TokenSet, authorization_url
from app.main import create_app
from app.repository import tables
from app.service import owner_auth, secret_crypto

EMAIL = "owner@example.com"
_PHRASE = "correct horse battery staple"

# Neutral placeholders, not credentials: the consent/token values are supplied to the
# routes and asserted back without any request leaving the process.
_CLIENT_ID = "portal-client-id"
_REDIRECT_URI = "https://portal.example.com/google/callback"
_CODE = "authorization-code-value"
_BEARER = "access-token-value"
_REFRESH = "refresh-token-value"

# A neutral placeholder for a foreign session row's CSRF value.
_CSRF = "x" * 32

_SCOPES = "https://www.googleapis.com/auth/calendar.events https://www.googleapis.com/auth/calendar.freebusy"


def _client(url: str, **settings_overrides) -> TestClient:
    # https: the session cookie is Secure, so a plain-http client would never send it back.
    return TestClient(
        create_app(Settings(database_url=url, **settings_overrides)),
        base_url="https://testserver",
        follow_redirects=False,
    )


def _key(url: str) -> str:
    return Settings(database_url=url).encryption_key.get_secret_value()


@pytest.fixture(autouse=True)
def _empty_tables(applied_migrations, clean_auth_tables):
    # ``clean_auth_tables`` empties owner_account/sessions/audit_log; also clear the
    # google_connection table so each test starts without a stored connection.
    with sa.create_engine(applied_migrations).connect() as conn:
        with conn.begin():
            conn.execute(sa.delete(tables.google_connection))
    yield


def _seed_owner(url: str):
    return owner_auth.create_owner(url, EMAIL, _PHRASE, _key(url), datetime.now(UTC))


def _login(client: TestClient, url: str):
    creation = _seed_owner(url)
    response = client.post(
        "/ui/api/login",
        json={"email": EMAIL, "password": _PHRASE, "code": pyotp.TOTP(creation.totp_secret).now()},
    )
    assert response.status_code == 200
    return response


def _seed_customer_session(url: str) -> None:
    now = datetime.now(UTC)
    id_hash = hashlib.sha256(b"customer-session").hexdigest()
    with sa.create_engine(url).connect() as conn:
        with conn.begin():
            conn.execute(
                sa.insert(tables.sessions).values(
                    id_hash=id_hash,
                    account_email="customer@example.com",
                    role="customer",
                    csrf_token=_CSRF,
                    created_at=now,
                    last_seen_at=now,
                )
            )


def _connection_rows(url: str) -> list[dict]:
    with sa.create_engine(url).connect() as conn:
        stmt = sa.select(tables.google_connection).order_by(tables.google_connection.c.calendar_id)
        return [dict(row) for row in conn.execute(stmt).mappings()]


@contextmanager
def _owner_client(url: str):
    """Yield ``(client, csrf_token)`` for a logged-in owner client."""
    client = _client(url, google_client_id=_CLIENT_ID, google_redirect_uri=_REDIRECT_URI)
    with client:
        csrf = _login(client, url).json()["csrfToken"]
        yield client, csrf


# ---------------------------------------------------------------- GET /connect (AC1, AC5)


@pytest.mark.req("P-ADR-004")
def test_connect_redirects_to_consent_url_with_session_state(applied_migrations):
    with _owner_client(applied_migrations) as (client, csrf):
        response = client.get("/ui/api/google-calendar/connect")

    assert response.status_code == 302
    assert response.headers["Location"] == authorization_url(
        client_id=_CLIENT_ID, redirect_uri=_REDIRECT_URI, state=csrf
    )

    query = parse_qs(urlsplit(response.headers["Location"]).query)
    assert query["scope"] == [_SCOPES]
    assert query["state"] == [csrf]


@pytest.mark.req("P-ADR-009")
def test_connect_401_without_session(applied_migrations):
    with _client(
        applied_migrations, google_client_id=_CLIENT_ID, google_redirect_uri=_REDIRECT_URI
    ) as client:
        response = client.get("/ui/api/google-calendar/connect")
    assert response.status_code == 401


@pytest.mark.req("P-ADR-009")
def test_connect_403_wrong_role(applied_migrations):
    _seed_customer_session(applied_migrations)
    with _client(
        applied_migrations, google_client_id=_CLIENT_ID, google_redirect_uri=_REDIRECT_URI
    ) as client:
        client.cookies.set("session", "customer-session")
        response = client.get("/ui/api/google-calendar/connect")
    assert response.status_code == 403


@pytest.mark.req("X5")
@pytest.mark.parametrize(
    "overrides",
    [
        {"google_client_id": "", "google_redirect_uri": _REDIRECT_URI},
        {"google_client_id": _CLIENT_ID, "google_redirect_uri": ""},
    ],
)
def test_connect_503_when_unconfigured(applied_migrations, overrides):
    with _client(applied_migrations, **overrides) as client:
        _login(client, applied_migrations)
        response = client.get("/ui/api/google-calendar/connect")

    assert response.status_code == 503
    assert response.json() == {
        "status": 503,
        "title": "Google Calendar connect is not configured.",
    }


# ---------------------------------------------------------------- GET /callback — success (AC2)


@pytest.mark.req("ADR-001")
def test_callback_success_stores_connection_and_redirects(applied_migrations, monkeypatch):
    captured = {}

    def fake_exchange_code(**kwargs):
        captured.update(kwargs)
        return TokenSet(access_token=_BEARER, refresh_token=_REFRESH)

    monkeypatch.setattr(google_connect_api, "exchange_code", fake_exchange_code)

    with _owner_client(applied_migrations) as (client, csrf):
        response = client.get(
            "/ui/api/google-calendar/callback",
            params={"code": _CODE, "state": csrf},
        )

    assert response.status_code == 302
    assert response.headers["Location"] == "/owner/google/callback?result=connected"
    assert captured["code"] == _CODE
    assert captured["redirect_uri"] == _REDIRECT_URI
    assert captured["client_id"] == _CLIENT_ID

    rows = _connection_rows(applied_migrations)
    assert len(rows) == 1
    assert rows[0]["calendar_id"] == "primary"
    assert rows[0]["connection_status"] == "connected"
    assert rows[0]["oauth_refresh_token"] != _REFRESH
    stored_token = rows[0]["oauth_refresh_token"]
    assert secret_crypto.decrypt_secret(_key(applied_migrations), stored_token) == _REFRESH


# ----------------------------------------------------- GET /callback — failures (AC3, AC4)


@pytest.mark.req("P3")
def test_callback_error_param_denied(applied_migrations, monkeypatch):
    def fail_if_called(**kwargs):  # pragma: no cover - never called
        pytest.fail("exchange_code must not run when Google reports an error")

    monkeypatch.setattr(google_connect_api, "exchange_code", fail_if_called)

    with _owner_client(applied_migrations) as (client, csrf):
        response = client.get(
            "/ui/api/google-calendar/callback",
            params={"error": "access_denied", "state": csrf},
        )

    assert response.status_code == 302
    assert response.headers["Location"] == "/owner/google/callback?result=denied"
    assert _connection_rows(applied_migrations) == []


@pytest.mark.req("P-ADR-009")
def test_callback_missing_state_403_and_no_row(applied_migrations, monkeypatch):
    def fail_if_called(**kwargs):  # pragma: no cover - never called
        pytest.fail("exchange_code must not run when state is missing")

    monkeypatch.setattr(google_connect_api, "exchange_code", fail_if_called)

    with _owner_client(applied_migrations) as (client, _):
        response = client.get(
            "/ui/api/google-calendar/callback",
            params={"code": _CODE},
        )

    assert response.status_code == 403
    assert response.json() == {"detail": "Google sign-in did not match the session."}
    assert _connection_rows(applied_migrations) == []


@pytest.mark.req("P-ADR-009")
def test_callback_state_mismatch_403_and_no_row(applied_migrations, monkeypatch):
    def fail_if_called(**kwargs):  # pragma: no cover - never called
        pytest.fail("exchange_code must not run when state does not match")

    monkeypatch.setattr(google_connect_api, "exchange_code", fail_if_called)

    with _owner_client(applied_migrations) as (client, _):
        response = client.get(
            "/ui/api/google-calendar/callback",
            params={"code": _CODE, "state": "other-session-state"},
        )

    assert response.status_code == 403
    assert response.json() == {"detail": "Google sign-in did not match the session."}
    assert _connection_rows(applied_migrations) == []


@pytest.mark.req("P-ADR-009")
def test_callback_missing_code_422(applied_migrations, monkeypatch):
    def fail_if_called(**kwargs):  # pragma: no cover - never called
        pytest.fail("exchange_code must not run when code is missing")

    monkeypatch.setattr(google_connect_api, "exchange_code", fail_if_called)

    with _owner_client(applied_migrations) as (client, csrf):
        response = client.get(
            "/ui/api/google-calendar/callback",
            params={"state": csrf},
        )

    assert response.status_code == 422
    assert response.json() == {"detail": "Missing authorisation code."}
    assert _connection_rows(applied_migrations) == []


@pytest.mark.req("P3")
@pytest.mark.parametrize(
    "failure",
    [
        pytest.param(
            lambda: senders.TemporaryFailure("Google OAuth token exchange unavailable"),
            id="temporary",
        ),
        pytest.param(
            lambda: senders.PermanentFailure("Google OAuth token exchange rejected"),
            id="permanent",
        ),
    ],
)
def test_callback_exchange_failure_result_error(applied_migrations, monkeypatch, failure):
    def fake_exchange_code(**kwargs):
        raise failure()

    monkeypatch.setattr(google_connect_api, "exchange_code", fake_exchange_code)

    with _owner_client(applied_migrations) as (client, csrf):
        response = client.get(
            "/ui/api/google-calendar/callback",
            params={"code": _CODE, "state": csrf},
        )

    assert response.status_code == 302
    assert response.headers["Location"] == "/owner/google/callback?result=error"
    assert _connection_rows(applied_migrations) == []


@pytest.mark.req("P3")
def test_callback_missing_refresh_token_result_error(applied_migrations, monkeypatch):
    def fake_exchange_code(**kwargs):
        return TokenSet(access_token=_BEARER, refresh_token=None)

    monkeypatch.setattr(google_connect_api, "exchange_code", fake_exchange_code)

    with _owner_client(applied_migrations) as (client, csrf):
        response = client.get(
            "/ui/api/google-calendar/callback",
            params={"code": _CODE, "state": csrf},
        )

    assert response.status_code == 302
    assert response.headers["Location"] == "/owner/google/callback?result=error"
    assert _connection_rows(applied_migrations) == []


# ---------------------------------------------------------------- GET /callback — authz


@pytest.mark.req("P-ADR-009")
def test_callback_401_without_session(applied_migrations):
    with _client(
        applied_migrations, google_client_id=_CLIENT_ID, google_redirect_uri=_REDIRECT_URI
    ) as client:
        response = client.get(
            "/ui/api/google-calendar/callback",
            params={"code": _CODE, "state": "any"},
        )
    assert response.status_code == 401


@pytest.mark.req("P-ADR-009")
def test_callback_403_wrong_role(applied_migrations):
    _seed_customer_session(applied_migrations)
    with _client(
        applied_migrations, google_client_id=_CLIENT_ID, google_redirect_uri=_REDIRECT_URI
    ) as client:
        client.cookies.set("session", "customer-session")
        response = client.get(
            "/ui/api/google-calendar/callback",
            params={"code": _CODE, "state": "any"},
        )
    assert response.status_code == 403
