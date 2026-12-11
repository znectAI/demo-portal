"""Advisory-lock repository (S3, issue-41).

Covers ``app.repository.jobs.try_advisory_lock``: the ``pg_try_advisory_lock``
context manager yields ``True`` when it takes the lock and ``False`` when another
connection already holds it, frees the lock when the block exits — on success or
on failure — and scopes the lock to the job name (P7 "one run at a time").
"""

import pytest

from app.repository.jobs import try_advisory_lock

JOB = "daily_update"


def test_lock_acquired_then_held_against_concurrent_run(applied_migrations):
    with try_advisory_lock(applied_migrations, JOB) as acquired:
        assert acquired is True
        # A second connection cannot take the same lock while the first holds it.
        with try_advisory_lock(applied_migrations, JOB) as concurrent:
            assert concurrent is False


@pytest.mark.req("P7")
def test_lock_released_after_block_exits(applied_migrations):
    with try_advisory_lock(applied_migrations, JOB) as acquired:
        assert acquired is True

    # The first block released the lock, so a later run proceeds.
    with try_advisory_lock(applied_migrations, JOB) as again:
        assert again is True


def test_lock_released_on_failure(applied_migrations):
    with pytest.raises(RuntimeError):
        with try_advisory_lock(applied_migrations, JOB):
            raise RuntimeError("the job blew up")

    # The ``finally`` unlock freed the lock even though the block raised.
    with try_advisory_lock(applied_migrations, JOB) as again:
        assert again is True


def test_lock_is_scoped_to_job_name(applied_migrations):
    with try_advisory_lock(applied_migrations, "job-a") as a:
        assert a is True
        # A different job name hashes to a different advisory key.
        with try_advisory_lock(applied_migrations, "job-b") as b:
            assert b is True
