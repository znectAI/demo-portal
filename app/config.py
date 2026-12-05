"""Application configuration (X5).

One typed pydantic-settings ``Settings`` object, loaded once at start-up from
the environment. ``DATABASE_URL`` and ``ENCRYPTION_KEY`` are required: a missing
value fails start-up naming the setting, and there is no ``TEST_DATABASE_URL``
fallback. ``ENCRYPTION_KEY`` is the Fernet key from the secret store (X5) that
encrypts data-at-rest secrets such as the TOTP secret (P-ADR-009 point 3); it is
a ``SecretStr`` so it is never exposed when settings are printed.
"""

from pydantic import SecretStr
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """The process configuration, read once from the environment."""

    database_url: str
    encryption_key: SecretStr
