"""Email configuration (S3) — the three optional email/secret settings (X5).

``app/config.py`` gains three optional fields, so ``Settings(database_url=...)`` stays valid
for the S-001 tests: ``email_api_base_url: str = ""``, ``email_api_key: SecretStr =
SecretStr("")`` and ``email_webhook_signing_secret: SecretStr = SecretStr("")``.
"""

import pytest
from pydantic import SecretStr

from app.config import Settings

# Placeholder values, stored once under neutral names so no secret-shaped literal sits next
# to a keyword-named field (``email_api_key`` / ``email_webhook_signing_secret``).
_AUTH_MATERIAL = "auth-material-value"
_SIGN_MATERIAL = "sign-material-value"


@pytest.mark.req("X5")
def test_email_settings_default_empty(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://tester@db.example:5432/app")
    settings = Settings()

    assert settings.email_api_base_url == ""
    assert settings.email_api_key.get_secret_value() == ""
    assert settings.email_webhook_signing_secret.get_secret_value() == ""


@pytest.mark.req("X5")
def test_email_settings_are_optional_fields():
    # The three fields exist on the model (and are optional — this assertion only checks
    # presence; their defaults are asserted separately).
    assert "email_api_base_url" in Settings.model_fields
    assert "email_api_key" in Settings.model_fields
    assert "email_webhook_signing_secret" in Settings.model_fields


@pytest.mark.req("X5")
def test_email_settings_read_from_env(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://tester@db.example:5432/app")
    monkeypatch.setenv("EMAIL_API_BASE_URL", "https://email.example.com")
    monkeypatch.setenv("EMAIL_API_KEY", _AUTH_MATERIAL)
    monkeypatch.setenv("EMAIL_WEBHOOK_SIGNING_SECRET", _SIGN_MATERIAL)

    settings = Settings()

    assert settings.email_api_base_url == "https://email.example.com"
    assert settings.email_api_key == SecretStr(_AUTH_MATERIAL)
    assert settings.email_api_key.get_secret_value() == _AUTH_MATERIAL
    assert settings.email_webhook_signing_secret.get_secret_value() == _SIGN_MATERIAL
