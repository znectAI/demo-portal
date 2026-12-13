"""``python -m app.loadtest`` — the load-test CLI (S-020, step S2).

Parses the run's flags (exactly one of ``--base-url`` / ``--local``), routes to the
matching scenario driver, prints the indicative-only report (which always ends with the
``CAVEAT``), and returns the exit code the go-live gate checks: 0 normally, 1 when
``--check`` finds a failing NFR-2/NFR-3 gate, 2 on a usage/config error or a refused
``--local`` run. It never produces go-live evidence.
"""

from __future__ import annotations

import argparse
import os
import sys

from app.loadtest.scenario import (
    NFR3_BOOKINGS,
    NFR3_VISITORS,
    LoadTestOptions,
    LoadTestSettings,
    LocalRunRefused,
    check,
    render_report,
    run_http_scenario,
    run_local_scenario,
)


class _UsageError(Exception):
    """A CLI usage error; ``main`` maps it to exit code 2."""


class _ArgumentParser(argparse.ArgumentParser):
    """An argparse parser whose ``error`` raises instead of calling ``sys.exit``."""

    def error(self, message: str) -> None:
        raise _UsageError(message)


def _exit_usage(parser: argparse.ArgumentParser, message: str) -> int:
    print(f"{parser.prog}: error: {message}", file=sys.stderr)
    return 2


def main(argv: list[str] | None = None) -> int:
    """Run the CLI and return its exit code (0 pass, 1 failed check, 2 error)."""
    defaults = LoadTestSettings()
    parser = _ArgumentParser(
        prog="python -m app.loadtest",
        description=(
            "Run the S-020 load test against the portal BFF and print an indicative-only "
            "report (never R-TEST-2 go-live evidence)."
        ),
    )
    parser.add_argument(
        "--base-url",
        default=defaults.loadtest_base_url,
        help="Target the portal BFF at this base URL (mutually exclusive with --local).",
    )
    parser.add_argument(
        "--local",
        action="store_true",
        help="Run in-process against a local, empty, disposable database.",
    )
    parser.add_argument("--visitors", type=int, default=NFR3_VISITORS)
    parser.add_argument("--bookings", type=int, default=NFR3_BOOKINGS)
    parser.add_argument("--percentile", type=int, default=95)
    parser.add_argument(
        "--check",
        action="store_true",
        help="Exit 1 when any NFR-2/NFR-3 gate does not pass.",
    )

    try:
        args = parser.parse_args(argv)
    except _UsageError as exc:
        return _exit_usage(parser, str(exc))

    base_url = args.base_url or ""
    if args.local == bool(base_url):
        # Both selectors given, or neither given with no default base URL.
        return _exit_usage(parser, "provide exactly one of --local or --base-url")

    options = LoadTestOptions(
        base_url="http://local" if args.local else base_url,
        visitors=args.visitors,
        bookings=args.bookings,
        percentile=args.percentile,
    )

    if args.local:
        database_url = os.environ.get("DATABASE_URL")
        encryption_key = os.environ.get("ENCRYPTION_KEY")
        if not database_url or not encryption_key:
            return _exit_usage(parser, "--local requires DATABASE_URL and ENCRYPTION_KEY")
        try:
            report = run_local_scenario(
                options, database_url=database_url, encryption_key=encryption_key
            )
        except LocalRunRefused as exc:
            print(str(exc), file=sys.stderr)
            return 2
    else:
        report = run_http_scenario(options)

    print(render_report(report))
    if args.check and not check(report):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
