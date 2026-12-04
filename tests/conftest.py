"""Shared test configuration for the S-001 backend skeleton.

The skeleton requires ``DATABASE_URL`` (X5). Backend tests run against the real
Postgres engine (constitution 17), so set a safe default here — the CI job's
``test`` service provides the same URL. Individual tests may override it (via
``monkeypatch``) or build a ``Settings`` with a different value.
"""

import os

import pytest

os.environ.setdefault(
    "DATABASE_URL",
    "postgresql+psycopg://postgres@localhost:5432/app_test",
)


def pytest_configure(config: pytest.Config) -> None:
    """Register the ``req`` marker a plan's tests use to name their criterion."""
    config.addinivalue_line(
        "markers",
        "req(id): acceptance criterion from docs/plans/issue-31.md this test proves",
    )
