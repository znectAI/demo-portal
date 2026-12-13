"""Load-test tool (S-020): drives ``GET /ui/api/slots`` and ``POST /ui/api/bookings``.

``python -m app.loadtest`` runs the CLI (step S2); the scenario, report, checks, pre-flight
and drivers live in :mod:`app.loadtest.scenario` (step S1). Every report is indicative only
and ends with the ``CAVEAT``.
"""

from app.loadtest.scenario import (
    CAVEAT,
    CONFIRM_P95_LIMIT_MS,
    NFR3_BOOKINGS,
    NFR3_VISITORS,
    SLOT_LIST_P95_LIMIT_MS,
    LoadTestOptions,
    LoadTestReport,
    LoadTestSettings,
    LocalRunRefused,
    build_report,
    check,
    ensure_empty_database,
    percentile,
    render_report,
    run_http_scenario,
    run_local_scenario,
)

__all__ = [
    "CAVEAT",
    "CONFIRM_P95_LIMIT_MS",
    "NFR3_BOOKINGS",
    "NFR3_VISITORS",
    "SLOT_LIST_P95_LIMIT_MS",
    "LoadTestOptions",
    "LoadTestReport",
    "LoadTestSettings",
    "LocalRunRefused",
    "build_report",
    "check",
    "ensure_empty_database",
    "percentile",
    "render_report",
    "run_http_scenario",
    "run_local_scenario",
]
