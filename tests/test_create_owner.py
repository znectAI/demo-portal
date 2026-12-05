"""create-owner command (S4) — UC-004.AC5's one-off provisioning.

Covers the CLI interface: ``create_owner_cmd(email, password, database_url, out)``
creates the account and prints the otpauth URI + secret + QR once; it refuses a
password under 12 characters and refuses a second account. ``main`` prompts for the
password and dispatches.
"""

import getpass
import io

import pytest
import sqlalchemy as sa
from cryptography.fernet import Fernet

from app.cli import create_owner_cmd, main
from app.repository import owners
from app.service import secret_crypto

EMAIL = "owner@example.com"
_PHRASE = "correct horse battery staple"
KEY = Fernet.generate_key().decode()


@pytest.fixture(autouse=True)
def _empty_auth_tables(clean_auth_tables):
    yield


def _load_account(url, email):
    with sa.create_engine(url).connect() as conn:
        return owners.load_account(conn, email)


def _mock_getpass(monkeypatch, value):
    monkeypatch.setattr(getpass, "getpass", lambda prompt="": value)
    # Cover either import style for the CLI's getpass use.
    monkeypatch.setattr("app.cli.getpass", lambda prompt="": value, raising=False)


@pytest.mark.req("UC-004.AC5")
def test_creates_account_and_shows_secret_once(applied_migrations):
    out = io.StringIO()
    rc = create_owner_cmd(EMAIL, _PHRASE, applied_migrations, KEY, out)

    assert rc == 0
    text = out.getvalue()

    account = _load_account(applied_migrations, EMAIL)
    assert account is not None
    # X5: the database holds the secret encrypted; the plaintext only in the output.
    assert account.totp_secret
    secret = secret_crypto.decrypt_secret(KEY, account.totp_secret)
    assert secret
    assert account.totp_secret != secret

    # The otpauth URI is printed once; the plaintext secret appears separately from
    # the URI that embeds it, and a QR grid (several non-empty rows) follows.
    assert text.count("otpauth://") == 1
    assert text.count(secret) >= 2
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    qr_lines = [line for line in lines if "otpauth://" not in line and secret not in line]
    assert len(qr_lines) >= 5


@pytest.mark.req("UC-004.AC5")
def test_short_password_refused(applied_migrations):
    out = io.StringIO()
    rc = create_owner_cmd(EMAIL, "x" * 11, applied_migrations, KEY, out)

    assert rc != 0
    assert "12" in out.getvalue()
    assert _load_account(applied_migrations, EMAIL) is None


@pytest.mark.req("UC-004.AC5")
def test_password_of_exactly_12_accepted(applied_migrations):
    out = io.StringIO()
    rc = create_owner_cmd(EMAIL, "x" * 12, applied_migrations, KEY, out)

    assert rc == 0
    assert _load_account(applied_migrations, EMAIL) is not None


@pytest.mark.req("UC-004.AC5")
def test_second_account_refused(applied_migrations):
    assert (
        create_owner_cmd("first@example.com", _PHRASE, applied_migrations, KEY, io.StringIO()) == 0
    )

    out = io.StringIO()
    rc = create_owner_cmd("second@example.com", _PHRASE, applied_migrations, KEY, out)

    assert rc != 0
    assert _load_account(applied_migrations, "second@example.com") is None
    assert _load_account(applied_migrations, "first@example.com") is not None


@pytest.mark.req("UC-004.AC5")
def test_main_prompts_and_creates(applied_migrations, monkeypatch, capsys):
    _mock_getpass(monkeypatch, _PHRASE)
    monkeypatch.setenv("DATABASE_URL", applied_migrations)

    rc = main(["create-owner", "--email", EMAIL])

    assert rc == 0
    assert "otpauth://" in capsys.readouterr().out
    assert _load_account(applied_migrations, EMAIL) is not None


@pytest.mark.req("UC-004.AC5")
def test_main_short_password_returns_nonzero(applied_migrations, monkeypatch, capsys):
    _mock_getpass(monkeypatch, "x" * 11)
    monkeypatch.setenv("DATABASE_URL", applied_migrations)

    rc = main(["create-owner", "--email", EMAIL])

    assert rc != 0
    assert _load_account(applied_migrations, EMAIL) is None
