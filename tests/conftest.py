"""Shared test configuration.

Backend tests run against the real Postgres engine (constitution 17), so set a safe
default ``DATABASE_URL`` here — the CI job's ``test`` service provides the same URL.
Individual tests may override it (via ``monkeypatch``) or build a ``Settings`` with a
different value.

``applied_migrations`` (S-003) runs ``alembic upgrade head`` once per session against
that URL, so the migration and repository-mapping tests exercise the migrated schema.
"""

import base64
import os
import secrets
import subprocess
import sys
from pathlib import Path

import pytest
import sqlalchemy as sa

from app.repository import tables

_REPO_ROOT = Path(__file__).resolve().parent.parent

_DEFAULT_DATABASE_URL = "postgresql+psycopg://postgres@localhost:5432/app_test"

os.environ.setdefault("DATABASE_URL", _DEFAULT_DATABASE_URL)
# A valid Fernet key so ``Settings()``-based tests (the api and CLI paths, which read
# the encryption key from the environment) build without a real secret store. Tests
# that exercise the service directly generate and pass their own key explicitly.
os.environ.setdefault("ENCRYPTION_KEY", base64.urlsafe_b64encode(secrets.token_bytes(32)).decode())


def pytest_configure(config: pytest.Config) -> None:
    """Register the ``req`` marker a plan's tests use to name their criterion."""
    config.addinivalue_line(
        "markers",
        "req(id): acceptance criterion from docs/plans/issue-31.md this test proves",
    )


@pytest.fixture(scope="session")
def applied_migrations() -> str:
    """Apply ``alembic upgrade head`` once, returning the ``DATABASE_URL`` used.

    The migration entry point is ``alembic upgrade head`` (constitution 15); running it
    as a subprocess exercises the same path an operator/CI would, with ``migrations/
    env.py`` resolving the URL from ``app.config.Settings``.
    """
    env = os.environ.copy()
    env.setdefault("DATABASE_URL", _DEFAULT_DATABASE_URL)

    result = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=_REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"alembic upgrade head failed\nstdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )
    return env["DATABASE_URL"]


@pytest.fixture
def clean_auth_tables(applied_migrations: str) -> None:
    """Empty the owner-auth tables (owner_account, sessions, audit_log) before a test.

    S-007's repository, service, api and CLI tests make global queries, so each test
    starts from an empty account/session/audit state.
    """
    with sa.create_engine(applied_migrations).connect() as conn:
        with conn.begin():
            conn.execute(sa.delete(tables.sessions))
            conn.execute(sa.delete(tables.audit_log))
            conn.execute(sa.delete(tables.owner_account))
    yield
