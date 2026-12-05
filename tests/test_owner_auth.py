"""Owner auth service (S2) — hashing, TOTP, login lockout, sessions, create_owner.

Covers UC-004.AC1 (correct password + valid code logs in, 5 failures lock for
15 minutes, 8-hour idle expiry), NFR-8 (Argon2id, lockout, session) and the S2
service interfaces: the constants, the AuthError hierarchy, hash/verify_password,
login, create_owner and get_authenticated_session. ``now`` is injected throughout
so no test sleeps.
"""

import hashlib
from datetime import UTC, datetime, timedelta

import pyotp
import pytest
import sqlalchemy as sa
from cryptography.fernet import Fernet

from app.repository import db, owners, sessions, tables
from app.service import owner_auth, secret_crypto

NOW = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)

EMAIL = "owner@example.com"
# Neutral names: a plaintext phrase (>=12 chars), never a cred-like literal.
_PHRASE = "correct horse battery staple"
_WRONG_PHRASE = "definitely-wrong"
_SHORT_PHRASE = "x" * 11

# A fresh Fernet key for the encryption-at-rest checks in this file.
KEY = Fernet.generate_key().decode()


@pytest.fixture(autouse=True)
def _empty_auth_tables(clean_auth_tables):
    yield


def _code(secret: str, now: datetime) -> str:
    """A TOTP code valid at ``now`` for ``secret`` (the RFC 6238 code calcuated at now)."""
    return pyotp.TOTP(secret).at(now)


def _create_owner(url: str, *, password: str = _PHRASE, now: datetime = NOW):
    return owner_auth.create_owner(url, EMAIL, password, KEY, now)


def _login(url: str, creation, *, password: str = _PHRASE, now: datetime = NOW) -> tuple[str, str]:
    return owner_auth.login(
        url, creation.email, password, _code(creation.totp_secret, now), KEY, now
    )


def _load_account(url: str):
    with sa.create_engine(url).connect() as conn:
        return owners.load_account(conn, EMAIL)


# ---------------------------------------------------------------- constants and errors


def test_auth_constants_match_nfr_8():
    assert owner_auth.MIN_PASSWORD_LENGTH == 12
    assert owner_auth.LOCKOUT_ATTEMPTS == 5
    assert owner_auth.LOCKOUT_MINUTES == 15
    assert owner_auth.SESSION_IDLE_HOURS == 8
    assert owner_auth.SESSION_ABSOLUTE_DAYS == 7


def test_auth_error_hierarchy():
    assert issubclass(owner_auth.AuthError, Exception)
    for exc in (
        owner_auth.InvalidCredentials,
        owner_auth.Locked,
        owner_auth.OwnerAlreadyExists,
        owner_auth.PasswordTooShort,
    ):
        assert issubclass(exc, owner_auth.AuthError)


def test_locked_carries_until():
    until = NOW + timedelta(minutes=15)
    assert owner_auth.Locked(until).until == until


def test_password_too_short_has_minimum_12():
    assert owner_auth.PasswordTooShort().minimum == 12


# ---------------------------------------------------------------- hashing


@pytest.mark.req("NFR-8")
def test_hash_is_argon2id_and_verifies():
    hashed = owner_auth.hash_password(_PHRASE)
    assert hashed != _PHRASE
    assert hashed.startswith("$argon2id$")
    # memory 64 MiB (65536 KiB), time cost 3, parallelism 1 (P-ADR-009).
    assert "m=65536" in hashed
    assert "t=3" in hashed
    assert "p=1" in hashed
    assert owner_auth.verify_password(hashed, _PHRASE) is True
    assert owner_auth.verify_password(hashed, _WRONG_PHRASE) is False


# ---------------------------------------------------------------- create_owner (service)


@pytest.mark.req("UC-004.AC5")
def test_create_owner_persists_account_and_issues_totp(applied_migrations):
    creation = owner_auth.create_owner(applied_migrations, EMAIL, _PHRASE, KEY, NOW)

    assert isinstance(creation, owner_auth.OwnerCreation)
    assert creation.email == EMAIL
    assert creation.totp_secret
    assert creation.provisioning_uri.startswith("otpauth://")

    account = _load_account(applied_migrations)
    assert account is not None
    # X5 / P-ADR-009 point 3: the secret is encrypted at rest, never the plaintext.
    assert account.totp_secret != creation.totp_secret
    assert secret_crypto.decrypt_secret(KEY, account.totp_secret) == creation.totp_secret
    assert owner_auth.verify_password(account.password_hash, _PHRASE) is True
    assert account.password_hash != _PHRASE


@pytest.mark.req("UC-004.AC5")
def test_create_owner_password_of_exactly_12_accepted(applied_migrations):
    creation = owner_auth.create_owner(applied_migrations, EMAIL, "x" * 12, KEY, NOW)
    assert creation.email == EMAIL
    assert _load_account(applied_migrations) is not None


@pytest.mark.req("UC-004.AC5")
def test_create_owner_short_password_refused(applied_migrations):
    with pytest.raises(owner_auth.PasswordTooShort) as exc_info:
        owner_auth.create_owner(applied_migrations, EMAIL, _SHORT_PHRASE, KEY, NOW)
    assert exc_info.value.minimum == 12
    assert _load_account(applied_migrations) is None


@pytest.mark.req("UC-004.AC5")
def test_create_owner_refuses_second_account(applied_migrations):
    owner_auth.create_owner(applied_migrations, EMAIL, _PHRASE, KEY, NOW)
    with pytest.raises(owner_auth.OwnerAlreadyExists):
        owner_auth.create_owner(applied_migrations, "second@example.com", _PHRASE, KEY, NOW)


# ---------------------------------------------------------------- login


@pytest.mark.req("UC-004.AC1")
@pytest.mark.req("NFR-8")
def test_login_success_returns_session_and_audits(applied_migrations):
    creation = _create_owner(applied_migrations)
    session_id, csrf = _login(applied_migrations, creation)

    assert session_id
    assert csrf

    session = owner_auth.get_authenticated_session(applied_migrations, session_id, NOW)
    assert isinstance(session, owner_auth.Session)
    assert session.account_email == EMAIL
    assert session.role == "owner"
    assert session.csrf_token == csrf

    # Success audits the login (X2) and resets the failed count.
    row = _audit_rows(applied_migrations)[0]
    assert row["event_type"] == "login"
    assert row["actor_email"] == EMAIL
    assert _load_account(applied_migrations).failed_login_count == 0


def _audit_rows(url: str) -> list[dict]:
    with sa.create_engine(url).connect() as conn:
        stmt = sa.select(tables.audit_log).order_by(tables.audit_log.c.id)
        return [dict(r) for r in conn.execute(stmt).mappings()]


@pytest.mark.req("UC-004.AC1")
@pytest.mark.req("NFR-8")
def test_login_wrong_email_password_or_code_raises_invalid_credentials(applied_migrations):
    creation = _create_owner(applied_migrations)
    good_code = _code(creation.totp_secret, NOW)

    with pytest.raises(owner_auth.InvalidCredentials):
        owner_auth.login(applied_migrations, "nobody@example.com", _PHRASE, good_code, KEY, NOW)
    with pytest.raises(owner_auth.InvalidCredentials):
        owner_auth.login(applied_migrations, EMAIL, _WRONG_PHRASE, good_code, KEY, NOW)
    with pytest.raises(owner_auth.InvalidCredentials):
        owner_auth.login(applied_migrations, EMAIL, _PHRASE, "000000", KEY, NOW)


@pytest.mark.req("UC-004.AC1")
@pytest.mark.req("NFR-8")
def test_five_failed_attempts_lock_for_15_minutes(applied_migrations):
    creation = _create_owner(applied_migrations)

    for _ in range(owner_auth.LOCKOUT_ATTEMPTS):
        with pytest.raises(owner_auth.InvalidCredentials):
            owner_auth.login(applied_migrations, EMAIL, _WRONG_PHRASE, "000000", KEY, NOW)

    # Even the right credentials are refused while locked.
    locked_attempt_at = NOW + timedelta(minutes=1)
    with pytest.raises(owner_auth.Locked) as exc_info:
        owner_auth.login(
            applied_migrations,
            EMAIL,
            _PHRASE,
            _code(creation.totp_secret, locked_attempt_at),
            KEY,
            locked_attempt_at,
        )
    assert exc_info.value.until == NOW + timedelta(minutes=owner_auth.LOCKOUT_MINUTES)

    account = _load_account(applied_migrations)
    assert account.locked_until == NOW + timedelta(minutes=15)
    assert account.failed_login_count == 0

    # After the lock window the correct credentials are accepted again.
    after = NOW + timedelta(minutes=16)
    session_id, csrf = owner_auth.login(
        applied_migrations,
        EMAIL,
        _PHRASE,
        _code(creation.totp_secret, after),
        KEY,
        after,
    )
    assert session_id
    assert csrf


@pytest.mark.req("UC-004.AC1")
def test_failed_logins_are_audited_with_outcome_and_never_the_secrets(applied_migrations):
    """X3/P-ADR-009: every login, success or failure, is audited without the
    password or code; a failure records its outcome (``invalid``/``locked``)."""
    _create_owner(applied_migrations)

    for _ in range(owner_auth.LOCKOUT_ATTEMPTS):
        with pytest.raises(owner_auth.InvalidCredentials):
            owner_auth.login(applied_migrations, EMAIL, _WRONG_PHRASE, "000000", KEY, NOW)
    with pytest.raises(owner_auth.Locked):
        owner_auth.login(
            applied_migrations, EMAIL, _PHRASE, "000000", KEY, NOW + timedelta(minutes=1)
        )

    rows = _audit_rows(applied_migrations)
    assert len(rows) == 6
    assert [row["event_type"] for row in rows] == ["login"] * 6
    assert [row["detail"] for row in rows[:5]] == ["invalid"] * 5
    assert rows[5]["detail"] == "locked"
    # The password and the code never reach the audit trail.
    for row in rows:
        detail = row["detail"] or ""
        assert _PHRASE not in detail
        assert _WRONG_PHRASE not in detail
        assert "000000" not in detail


@pytest.mark.req("UC-004.AC1")
def test_login_unknown_email_verifies_dummy_hash(applied_migrations, monkeypatch):
    """X3: an unknown email still pays for an Argon2 verify against a fixed dummy
    hash, so the response time does not reveal which emails exist."""
    _create_owner(applied_migrations)

    verified = []
    real_verify = owner_auth.verify_password

    def spy(password_hash: str, password: str) -> bool:
        verified.append(password_hash)
        return real_verify(password_hash, password)

    monkeypatch.setattr(owner_auth, "verify_password", spy)
    with pytest.raises(owner_auth.InvalidCredentials):
        owner_auth.login(applied_migrations, "nobody@example.com", _PHRASE, "000000", KEY, NOW)

    assert verified == [owner_auth._DUMMY_PASSWORD_HASH]
    assert owner_auth._DUMMY_PASSWORD_HASH.startswith("$argon2id$")
    # The unknown-email failure is audited with outcome "invalid" and no secrets.
    assert _audit_rows(applied_migrations)[0]["detail"] == "invalid"


# ---------------------------------------------------------------- sessions


@pytest.mark.req("UC-004.AC1")
@pytest.mark.req("NFR-8")
def test_eight_hour_idle_expires_session(applied_migrations):
    creation = _create_owner(applied_migrations)

    sid_valid, _ = _login(applied_migrations, creation)
    sid_expired, _ = _login(applied_migrations, creation)

    assert (
        owner_auth.get_authenticated_session(
            applied_migrations, sid_valid, NOW + timedelta(hours=7, minutes=59)
        )
        is not None
    )
    # 8 hours without activity: the session is gone.
    assert (
        owner_auth.get_authenticated_session(
            applied_migrations, sid_expired, NOW + timedelta(hours=8)
        )
        is None
    )


@pytest.mark.req("NFR-8")
def test_valid_session_read_refreshes_last_seen(applied_migrations):
    creation = _create_owner(applied_migrations)
    sid, _ = _login(applied_migrations, creation)

    # The first read at +7h refreshes last_seen, so +13h is still within 8h of activity.
    assert owner_auth.get_authenticated_session(applied_migrations, sid, NOW + timedelta(hours=7))
    assert owner_auth.get_authenticated_session(applied_migrations, sid, NOW + timedelta(hours=13))
    # 8h after the last refresh the session idles out.
    assert (
        owner_auth.get_authenticated_session(applied_migrations, sid, NOW + timedelta(hours=21))
        is None
    )


@pytest.mark.req("NFR-8")
def test_seven_day_absolute_expiry(applied_migrations):
    creation = _create_owner(applied_migrations)
    sid, _ = _login(applied_migrations, creation)

    # Keep idle fresh while the absolute clock approaches 7 days.
    id_hash = hashlib.sha256(sid.encode()).hexdigest()
    near_7_days = NOW + timedelta(days=7) - timedelta(hours=1)
    with db.transaction(applied_migrations) as conn:
        sessions.touch_session(conn, id_hash, near_7_days)

    assert owner_auth.get_authenticated_session(applied_migrations, sid, near_7_days) is not None
    assert (
        owner_auth.get_authenticated_session(applied_migrations, sid, NOW + timedelta(days=7))
        is None
    )


def test_unknown_session_id_returns_none(applied_migrations):
    assert owner_auth.get_authenticated_session(applied_migrations, "not-a-session", NOW) is None
