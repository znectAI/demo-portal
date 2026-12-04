"""Alembic environment: run migrations against the configured Postgres.

The URL is never hardcoded (X5): it comes from ``app.config.Settings().database_url``,
read from the process environment. ``target_metadata`` is the repository's six-table
metadata, so ``alembic revision --autogenerate`` measures against the same schema the
repository uses, and the initial migration creates exactly those tables.

This file lives outside ``app`` (the migrations package is at the repo root), so
importing SQLAlchemy here does not violate P-ADR-006's database-owner contract, which
import-linter scopes to ``app`` only.
"""

from logging.config import fileConfig

from alembic import context
from sqlalchemy import create_engine, pool

from app.config import Settings
from app.repository.tables import metadata

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = metadata


def _database_url() -> str:
    """Resolve the database URL from the typed settings, not from alembic.ini."""
    return Settings().database_url


def run_migrations_offline() -> None:
    """Emit SQL instead of connecting: still resolves the URL from ``Settings``."""
    context.configure(
        url=_database_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Connect and run the revisions, each inside its own transaction."""
    connectable = create_engine(_database_url(), poolclass=pool.NullPool)

    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
