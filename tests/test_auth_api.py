"""BFF auth routes (S3) — login/session endpoints and the login error mappings.

Covers UC-004.AC1's HTTP half: POST /ui/api/login 200 (session cookie + csrfToken) and
401 (EX-WEB-13/14), GET /ui/api/session 200/401 (including after 8-hour idle expiry),
and ``require_role``'s CSRF 403 on unsafe methods. ``create_app`` wires the auth router
under ``/ui/api``.
"""

import hashlib
import re
from datetime import UTC, datetime, timedelta

import pyotp
import pytest
import sqlalchemy as sa
from fastapi import Depends
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.repository import tables
from app.service import owner_auth

URL = "postgresql+psycopg://postgres@localhost:5432/app_test"

EMAIL = "owner@example.com"
_PHRASE = "correct horse battery staple"
_WRONG_PHRASE = "definitely-wrong"

_SET_COOKIE_RE = re.compile(r"session=([^;\s]+)")


@pytest.fixture(autouse=True)
def _empty_auth_tables(clean_auth_tables):
    yield


def _client(url: str = URL) -> TestClient:
    # https: the session cookie is Secure, so a plain-http client would never send it back.
    return TestClient(create_app(Settings(database_url=url)), base_url="https://testserver")


def _seed_owner(url):
    # The api layer reads the encryption key from Settings; seed with the same key.
    key = Settings().encryption_key.get_secret_value()
    return owner_auth.create_owner(url, EMAIL, _PHRASE, key, datetime.now(UTC))


def _live_code(secret: str) -> str:
    return pyotp.TOTP(secret).now()


def _assert_session_cookie(response) -> str:
    """Return the session cookie value and assert its security attributes."""
    header = response.headers.get("set-cookie", "")
    assert header, "login must set a session cookie"
    lower = header.lower()
    assert "httponly" in lower
    assert "secure" in lower
    assert "samesite=lax" in lower
    assert "path=/" in lower
    match = _SET_COOKIE_RE.search(header)
    assert match, f"session cookie not found in {header!r}"
    return match.group(1)


def _login(client, *, password=_PHRASE, seed=None):
    creation = seed if seed is not None else _seed_owner(URL)
    return client.post(
        "/ui/api/login",
        json={"email": EMAIL, "password": password, "code": _live_code(creation.totp_secret)},
    )


@pytest.mark.req("UC-004.AC1")
def test_login_success_sets_session_cookie(applied_migrations):
    with _client(applied_migrations) as client:
        creation = _seed_owner(applied_migrations)
        response = _login(client, seed=creation)
    assert response.status_code == 200
    body = response.json()
    assert body["email"] == EMAIL
    assert body["role"] == "owner"
    assert body["csrfToken"]
    _assert_session_cookie(response)


@pytest.mark.req("UC-004.AC1")
def test_login_invalid_credentials_returns_ex_web_13(applied_migrations):
    with _client(applied_migrations) as client:
        _seed_owner(applied_migrations)
        response = client.post(
            "/ui/api/login",
            json={"email": EMAIL, "password": _WRONG_PHRASE, "code": "000000"},
        )
    assert response.status_code == 401
    assert response.json() == {
        "error": {"kind": "invalid", "message": "The email, password or code is not right."}
    }


@pytest.mark.req("NFR-8")
def test_login_locked_returns_ex_web_14(applied_migrations):
    with _client(applied_migrations) as client:
        _seed_owner(applied_migrations)
        for _ in range(5):
            response = client.post(
                "/ui/api/login",
                json={"email": EMAIL, "password": _WRONG_PHRASE, "code": "000000"},
            )
            assert response.status_code == 401
        response = client.post(
            "/ui/api/login",
            json={"email": EMAIL, "password": _PHRASE, "code": "000000"},
        )
    assert response.status_code == 401
    error = response.json()["error"]
    assert error["kind"] == "locked"
    assert re.fullmatch(r"[0-9a-f]{8}", error["reference"])
    assert "Try again after" in error["message"]


@pytest.mark.req("UC-004.AC1")
def test_session_endpoint_returns_owner(applied_migrations):
    with _client(applied_migrations) as client:
        creation = _seed_owner(applied_migrations)
        assert _login(client, seed=creation).status_code == 200
        response = client.get("/ui/api/session")
    assert response.status_code == 200
    body = response.json()
    assert body["email"] == EMAIL
    assert body["role"] == "owner"
    assert body["csrfToken"]


@pytest.mark.req("UC-004.AC1")
def test_session_endpoint_401_without_cookie(applied_migrations):
    with _client(applied_migrations) as client:
        response = client.get("/ui/api/session")
    assert response.status_code == 401
    # No cookie was sent, so the BFF must not claim the session merely expired.
    assert "sessionExpired" not in response.text


@pytest.mark.req("UC-004.AC1")
@pytest.mark.req("NFR-8")
def test_session_endpoint_401_after_idle_expiry(applied_migrations):
    with _client(applied_migrations) as client:
        creation = _seed_owner(applied_migrations)
        login = _login(client, seed=creation)
        assert login.status_code == 200
        cookie = _assert_session_cookie(login)

        # Age the session beyond the 8-hour idle limit, then the next call must 401.
        id_hash = hashlib.sha256(cookie.encode()).hexdigest()
        with sa.create_engine(applied_migrations).connect() as conn:
            with conn.begin():
                conn.execute(
                    sa.update(tables.sessions)
                    .where(tables.sessions.c.id_hash == id_hash)
                    .values(last_seen_at=datetime.now(UTC) - timedelta(hours=9))
                )

        response = client.get("/ui/api/session")
    assert response.status_code == 401
    # A cookie was sent but rejected: the BFF reports sessionExpired (EX-WEB-15).
    assert response.json()["error"]["kind"] == "sessionExpired"


@pytest.mark.req("NFR-8")
def test_require_role_csrf_on_unsafe_method(applied_migrations):
    from app.api.auth import require_role

    app = create_app(Settings(database_url=applied_migrations))

    @app.post("/owner/unsafe")
    def _unsafe(_: dict = Depends(require_role("owner"))):  # noqa: B008
        return {"ok": True}

    with TestClient(app, base_url="https://testserver") as client:
        # No session cookie → 401.
        assert client.post("/owner/unsafe").status_code == 401

        creation = _seed_owner(applied_migrations)
        login = client.post(
            "/ui/api/login",
            json={"email": EMAIL, "password": _PHRASE, "code": _live_code(creation.totp_secret)},
        )
        assert login.status_code == 200
        csrf = login.json()["csrfToken"]

        # Unsafe method without the CSRF header (or with a wrong one) → 403.
        assert client.post("/owner/unsafe").status_code == 403
        assert client.post("/owner/unsafe", headers={"X-CSRF-Token": "wrong"}).status_code == 403
        assert client.post("/owner/unsafe", headers={"X-CSRF-Token": csrf}).status_code == 200
