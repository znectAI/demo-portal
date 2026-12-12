"""Application configuration (X5).

One typed pydantic-settings ``Settings`` object, loaded once at start-up from
the environment. ``DATABASE_URL`` and ``ENCRYPTION_KEY`` are required: a missing
value fails start-up naming the setting, and there is no ``TEST_DATABASE_URL``
fallback. ``ENCRYPTION_KEY`` is the Fernet key from the secret store (X5) that
encrypts data-at-rest secrets such as the TOTP secret (P-ADR-009 point 3); it is
a ``SecretStr`` so it is never exposed when settings are printed.

The three email-service settings (S-005) are all optional so that
``Settings(database_url=...)`` stays valid for the S-001 configuration tests:
the email base URL is empty until a provider is wired, and the two secrets are
empty ``SecretStr`` values read from the hosting secret store (R-SEC-1). The
two Google OAuth settings (S-010) follow the same rule: they default empty and
are only populated once the provider is wired, so the standalone configuration
tests still build a valid ``Settings``.
"""

from pydantic import SecretStr
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """The process configuration, read once from the environment."""

    database_url: str
    encryption_key: SecretStr
    email_api_base_url: str = ""
    email_api_key: SecretStr = SecretStr("")
    email_webhook_signing_secret: SecretStr = SecretStr("")
    google_client_id: str = ""
    google_client_secret: SecretStr = SecretStr("")
    google_redirect_uri: str = ""
    turnstile_secret_key: SecretStr = SecretStr("")
