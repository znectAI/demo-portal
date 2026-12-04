"""Application configuration (X5).

One typed pydantic-settings ``Settings`` object, loaded once at start-up from
the environment. ``DATABASE_URL`` is required: a missing value fails start-up
naming the setting, and there is no ``TEST_DATABASE_URL`` fallback.
"""

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """The process configuration, read once from the environment."""

    database_url: str
