"""Owner authentication service (S-007, X3): hashing, TOTP, login lockout,
sessions and the one-off ``create_owner`` provisioning.

The service owns the login/create/session-expiry decisions and delegates every
database read and write to the repository through ``db.transaction`` — it never
imports the database libraries (P-ADR-006 rule 4). ``now`` is injected so the
lockout and expiry rules stay testable without sleeping (UTC throughout).
"""

import hashlib
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta

import pyotp
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError

from app.canonical.enums import AuditEventType
from app.canonical.models import OwnerAccount
from app.repository import audit, db, owners, sessions
from app.repository.sessions import SessionRow
from app.service import secret_crypto

# P-ADR-009 point 4 / NFR-8 defaults (R-SEC-4): 5 attempts then a 15-minute lock,
# an 8-hour idle session limit and a 7-day absolute limit.
MIN_PASSWORD_LENGTH = 12
LOCKOUT_ATTEMPTS = 5
LOCKOUT_MINUTES = 15
SESSION_IDLE_HOURS = 8
SESSION_ABSOLUTE_DAYS = 7

# P-ADR-009 point 2: Argon2id with memory 64 MiB (65536 KiB), time cost 3, parallelism 1.
_password_hasher = PasswordHasher(memory_cost=65536, time_cost=3, parallelism=1)

# P-ADR-009 point 3: RFC 6238 TOTP, 30-second step, ±1 step window. S-007 checks the
# window only; replay suppression ("a used code is refused again") needs a persisted
# last-code field the canonical model does not yet have.
_TOTP_WINDOW = 1

# A real Argon2id hash of a fixed, non-secret phrase. On a login for an email with no
# account, ``login`` verifies the submitted password against this hash and discards the
# result, so the response time does not reveal whether an account exists (X3: one
# message, never which part). The salt is random, so the value differs per process; it
# only needs to be a valid, costly hash.
_DUMMY_PASSWORD_HASH = _password_hasher.hash("owner-login-timing-equaliser")


class AuthError(Exception):
    """Base for every owner-auth domain error."""


class InvalidCredentials(AuthError):
    """The email, password or code is wrong — one message, never which part."""


class Locked(AuthError):
    """The account is locked out; it carries the moment the lock ends."""

    def __init__(self, until: datetime) -> None:
        super().__init__(f"account locked until {until.isoformat()}")
        self.until = until


class OwnerAlreadyExists(AuthError):
    """An owner account already exists; the command refuses a second one."""


class PasswordTooShort(AuthError):
    """The password is under the minimum length."""

    def __init__(self, minimum: int = MIN_PASSWORD_LENGTH) -> None:
        super().__init__(f"password must be at least {minimum} characters")
        self.minimum = minimum


@dataclass(frozen=True)
class OwnerCreation:
    """The result of provisioning the first owner account."""

    email: str
    totp_secret: str
    provisioning_uri: str


@dataclass(frozen=True)
class Session:
    """A valid authenticated session, as the service exposes it to the api layer."""

    account_email: str
    role: str
    csrf_token: str


def _session_id_hash(session_id: str) -> str:
    """The row key for an opaque session id (its SHA-256 hex, X3)."""
    return hashlib.sha256(session_id.encode()).hexdigest()


def hash_password(password: str) -> str:
    """Hash ``password`` with Argon2id using the P-ADR-009 parameters."""
    return _password_hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    """Return ``True`` when ``password`` matches the stored Argon2id hash."""
    try:
        _password_hasher.verify(password_hash, password)
    except (VerificationError, ValueError):  # mismatch, or a malformed stored hash
        return False
    return True


def _totp_valid(secret: str, code: str, now: datetime) -> bool:
    """Return ``True`` when ``code`` is valid at ``now`` within the ±1 step window."""
    return pyotp.TOTP(secret).verify(code, for_time=now, valid_window=_TOTP_WINDOW)


def _record_login_failure(conn, account: OwnerAccount, now: datetime) -> None:
    """Count one failed attempt, locking the account at the limit (count resets)."""
    new_count = account.failed_login_count + 1
    if new_count >= LOCKOUT_ATTEMPTS:
        failed_login_count = 0
        locked_until = now + timedelta(minutes=LOCKOUT_MINUTES)
    else:
        failed_login_count = new_count
        locked_until = None
    owners.update_login_failure(
        conn,
        account.email,
        failed_login_count=failed_login_count,
        locked_until=locked_until,
    )


def create_owner(
    database_url: str, email: str, password: str, encryption_key: str, now: datetime
) -> OwnerCreation:
    """Provision the first owner account and return its authenticator setup.

    Refuses a password under ``MIN_PASSWORD_LENGTH`` and any account when one
    already exists (the portal has a single owner, so a second is refused). The
    TOTP secret is encrypted at rest under ``encryption_key`` (P-ADR-009 point 3 /
    X5); only the plaintext is returned to the caller, once.
    """
    if len(password) < MIN_PASSWORD_LENGTH:
        raise PasswordTooShort()

    totp_secret = pyotp.random_base32()
    with db.transaction(database_url) as conn:
        if owners.load_any_account(conn) is not None:
            raise OwnerAlreadyExists()
        owners.insert_account(
            conn,
            OwnerAccount(
                email=email,
                password_hash=hash_password(password),
                totp_secret=secret_crypto.encrypt_secret(encryption_key, totp_secret),
                failed_login_count=0,
                locked_until=None,
            ),
        )

    provisioning_uri = pyotp.TOTP(totp_secret).provisioning_uri(name=email)
    return OwnerCreation(email=email, totp_secret=totp_secret, provisioning_uri=provisioning_uri)


def login(
    database_url: str,
    email: str,
    password: str,
    code: str,
    encryption_key: str,
    now: datetime,
) -> tuple[str, str]:
    """Authenticate the owner and start a server-side session.

    Returns ``(session_id, csrf_token)``. Raises ``Locked`` while the account's
    lock is live, else ``InvalidCredentials`` for any wrong email/password/code
    (never revealing which part). Every attempt — success or failure — is audited
    with its outcome (``invalid``/``locked``) and never the password or code (X2/X3).
    Success resets the failed count, creates the session and audits the login.
    """
    # The failure-count update and the success write must persist, but a domain
    # error is still raised to the caller — so commit inside the transaction and
    # raise after it. ``db.transaction`` rolls back on an exception, which would
    # otherwise discard a just-written lockout count.
    error: AuthError | None = None
    result: tuple[str, str] | None = None
    with db.transaction(database_url) as conn:
        account = owners.load_account(conn, email)
        if account is None:
            # X3: one message, never which part. Verify against the fixed dummy hash
            # so an unknown email costs the same as a known account with a wrong
            # password, and audit the failure (outcome "invalid") without the secrets.
            verify_password(_DUMMY_PASSWORD_HASH, password)
            audit.record(conn, actor_email=email, event_type=AuditEventType.LOGIN, detail="invalid")
            error = InvalidCredentials()
        elif account.locked_until is not None and account.locked_until > now:
            audit.record(conn, actor_email=email, event_type=AuditEventType.LOGIN, detail="locked")
            error = Locked(account.locked_until)
        elif not verify_password(account.password_hash, password) or not _totp_valid(
            secret_crypto.decrypt_secret(encryption_key, account.totp_secret), code, now
        ):
            _record_login_failure(conn, account, now)
            audit.record(conn, actor_email=email, event_type=AuditEventType.LOGIN, detail="invalid")
            error = InvalidCredentials()
        else:
            owners.update_login_failure(conn, email, failed_login_count=0, locked_until=None)
            session_id = secrets.token_urlsafe(32)
            csrf_token = secrets.token_urlsafe(32)
            sessions.create_session(
                conn,
                SessionRow(
                    id_hash=_session_id_hash(session_id),
                    account_email=email,
                    role="owner",
                    csrf_token=csrf_token,
                    created_at=now,
                    last_seen_at=now,
                ),
            )
            audit.record(conn, actor_email=email, event_type=AuditEventType.LOGIN)
            result = (session_id, csrf_token)

    if error is not None:
        raise error
    assert result is not None  # the else branch always sets it
    return result


def get_authenticated_session(database_url: str, session_id: str, now: datetime) -> Session | None:
    """Return the session for ``session_id`` if it is still valid, else ``None``.

    ``None`` when the id is unknown or the session is past its 8-hour idle
    (``last_seen_at``) or 7-day absolute (``created_at``) limit. A valid read
    refreshes ``last_seen_at`` so continued activity keeps it alive.
    """
    id_hash = _session_id_hash(session_id)
    with db.transaction(database_url) as conn:
        row = sessions.load_session(conn, id_hash)
        if row is None:
            return None
        if now - row.last_seen_at >= timedelta(hours=SESSION_IDLE_HOURS):
            return None
        if now - row.created_at >= timedelta(days=SESSION_ABSOLUTE_DAYS):
            return None

        sessions.touch_session(conn, id_hash, now)
        return Session(account_email=row.account_email, role=row.role, csrf_token=row.csrf_token)
