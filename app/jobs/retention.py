"""Retention/anonymisation job (S-021): the X4 / ADR-002 daily retention run.

``run`` starts its own trace (one run, one trace id — X1) and applies each
``RETENTION_RULES`` entry through the repository, mapping every table back to its
``RetentionRun`` count. It then logs one ``info`` line under layer ``jobs`` with the
per-table counts and no customer PII, and returns the counts. It is the daily body only:
the scheduler process that calls it once a day is a shared deployment concern, and there
is no APScheduler/cron dependency. Idempotency comes from the repository's bounded
predicates plus the anonymise guard (matching the outbox precedent), so a missed day
catches up everything past the date.

Only the repository imports the database libraries (P-ADR-006 rule 4); this module
imports the repository and observability only.
"""

import logging
from dataclasses import dataclass
from datetime import datetime

from app.observability import new_trace
from app.repository import retention as repo
from app.repository.jobs import try_advisory_lock

logger = logging.getLogger("app.jobs")

_JOB_NAME = "retention"

# The RetentionRun field each table's affected-row count maps to.
_FIELD_BY_TABLE = {
    "appointments": "appointments_anonymised",
    "email_log": "email_log_deleted",
    "audit_log": "audit_log_deleted",
    "outbox": "outbox_deleted",
}


@dataclass(frozen=True)
class RetentionRun:
    """Counts for one ``run``: rows anonymised/deleted per table."""

    appointments_anonymised: int = 0
    email_log_deleted: int = 0
    audit_log_deleted: int = 0
    outbox_deleted: int = 0


def run(database_url: str, now: datetime) -> RetentionRun:
    """The P7 daily retention job: apply the rules and return the per-table counts.

    Starts its own trace, takes the job's advisory lock (P7 "one run at a time"),
    and when another process already holds it logs "skipped" and returns an
    all-zero result without applying any rule. Otherwise applies each
    ``RETENTION_RULES`` entry and returns the counts.
    """
    new_trace()
    with try_advisory_lock(database_url, _JOB_NAME) as acquired:
        if not acquired:
            logger.info(
                "retention skipped: already running",
                extra={"layer": "jobs", "event": "job"},
            )
            return RetentionRun()

        counts = {field: 0 for field in _FIELD_BY_TABLE.values()}
        for rule in repo.RETENTION_RULES:
            counts[_FIELD_BY_TABLE[rule.table]] = repo.apply_rule(database_url, rule, now)
        result = RetentionRun(**counts)

        logger.info(
            "retention: appointments_anonymised=%d email_log_deleted=%d "
            "audit_log_deleted=%d outbox_deleted=%d",
            result.appointments_anonymised,
            result.email_log_deleted,
            result.audit_log_deleted,
            result.outbox_deleted,
            extra={"layer": "jobs", "event": "retention_run"},
        )
        return result
