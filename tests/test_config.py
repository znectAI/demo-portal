"""Tests for ``app/config.py`` — the X5 configuration and secrets pattern.

Covers: one typed pydantic-settings ``Settings`` with required ``DATABASE_URL``
and ``ENCRYPTION_KEY`` (the Fernet key for data-at-rest secrets), loaded once at
start-up; a missing value fails naming the setting and no ``TEST_DATABASE_URL``
fallback exists.
"""

import base64
import secrets

import pydantic
import pytest
from pydantic import SecretStr
from pydantic_settings import BaseSettings

from app.config import Settings
from app.main import create_app


@pytest.mark.req("X5")
def test_settings_is_base_settings_subclass():
    assert issubclass(Settings, BaseSettings)


@pytest.mark.req("X5")
def test_settings_reads_database_url(monkeypatch):
    url = "postgresql+psycopg://tester@db.example:5432/app"
    monkeypatch.setenv("DATABASE_URL", url)
    assert Settings().database_url == url


@pytest.mark.req("X5")
def test_settings_reads_encryption_key_as_secret(monkeypatch):
    key = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()
    monkeypatch.setenv("ENCRYPTION_KEY", key)
    settings = Settings(database_url="postgresql+psycopg://tester@db.example:5432/app")
    assert isinstance(settings.encryption_key, SecretStr)
    assert settings.encryption_key.get_secret_value() == key


@pytest.mark.req("X5")
def test_missing_encryption_key_fails_naming_setting(monkeypatch):
    monkeypatch.delenv("ENCRYPTION_KEY", raising=False)
    with pytest.raises(pydantic.ValidationError) as exc_info:
        Settings(database_url="postgresql+psycopg://tester@db.example:5432/app")
    assert "encryption_key" in str(exc_info.value)


@pytest.mark.req("X5")
def test_missing_database_url_fails_naming_setting(monkeypatch):
    # ``TEST_DATABASE_URL`` must be ignored: there is no fallback to it (S-001 / X5).
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("TEST_DATABASE_URL", "postgresql+psycopg://postgres@localhost:5432/other")

    assert "test_database_url" not in Settings.model_fields

    with pytest.raises(pydantic.ValidationError) as exc_info:
        Settings()
    assert "database_url" in str(exc_info.value)

    # The composition root builds Settings() on start-up, so it fails the same way.
    with pytest.raises(pydantic.ValidationError) as exc_info:
        create_app()
    assert "database_url" in str(exc_info.value)


# ---------------------------------------------------------------- Google OAuth settings (S-010)


@pytest.mark.req("X5")
def test_google_client_id_defaults_empty():
    settings = Settings(database_url="postgresql+psycopg://tester@db.example:5432/app")
    assert settings.google_client_id == ""


@pytest.mark.req("X5")
def test_google_client_secret_defaults_empty_secret():
    settings = Settings(database_url="postgresql+psycopg://tester@db.example:5432/app")
    assert isinstance(settings.google_client_secret, SecretStr)
    assert settings.google_client_secret.get_secret_value() == ""


# ------------------------------------------------------ Google OAuth redirect URI (S-014)


@pytest.mark.req("X5")
def test_google_redirect_uri_defaults_empty():
    settings = Settings(database_url="postgresql+psycopg://tester@db.example:5432/app")
    assert settings.google_redirect_uri == ""


@pytest.mark.req("X5")
def test_google_redirect_uri_reads_env(monkeypatch):
    uri = "https://portal.example.com/google/callback"
    monkeypatch.setenv("GOOGLE_REDIRECT_URI", uri)
    settings = Settings(database_url="postgresql+psycopg://tester@db.example:5432/app")
    assert settings.google_redirect_uri == uri


# ------------------------------------------------------ Turnstile secret (S-012)


@pytest.mark.req("X5")
def test_turnstile_secret_key_defaults_empty_secret():
    # Like the Google/email secrets, the Turnstile server-side secret is optional so the
    # standalone configuration tests still build a valid Settings before keys are provided.
    settings = Settings(database_url="postgresql+psycopg://tester@db.example:5432/app")
    assert isinstance(settings.turnstile_secret_key, SecretStr)
    assert settings.turnstile_secret_key.get_secret_value() == ""
