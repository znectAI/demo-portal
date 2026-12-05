"""Application configuration (X5).

One typed pydantic-settings ``Settings`` object, loaded once at start-up from
the environment. ``DATABASE_URL`` is required: a missing value fails start-up
naming the setting, and there is no ``TEST_DATABASE_URL`` fallback.

The three email-service settings (S-005) are all optional so that
``Settings(database_url=...)`` stays valid for the S-001 configuration tests:
the email base URL is empty until a provider is wired, and the two secrets are
empty ``SecretStr`` values read from the hosting secret store (R-SEC-1).
"""

from pydantic import SecretStr
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """The process configuration, read once from the environment."""

    database_url: str
    email_api_base_url: str = ""
    email_api_key: SecretStr = SecretStr("")
    email_webhook_signing_secret: SecretStr = SecretStr("")
