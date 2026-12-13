"""Busy-time poll job (S-015, S2): the 5-minute ``run`` that drives the poll service.

The scheduler (``app.jobs.scheduler``) calls ``run`` every 5 minutes. ``run`` starts its own
trace, takes the ``busy_time`` advisory lock (P7 "one run at a time"), and when another
process already holds it logs "skipped" and returns an all-zero ``BusyTimePoll`` without
building a reader or polling. Otherwise it builds a ``BusyReader`` from the registered
factory (``_reader_factory``) and hands it to :func:`app.service.busy_time.poll`, then logs
one ``info`` line with the counts.

The reader factory is wired once per process in :mod:`app.jobs.wiring`.
``make_busy_reader_factory`` returns a ``BusyReaderFactory`` whose each call loads the
decrypted Google credentials and, when connected, refreshes the access token once (per run)
and closes over ``calendar_id`` + token; a not-connected portal short-circuits to an
always-``None`` reader with no network call. The reader maps ``freebusy`` integration
intervals onto the cache's ``BusyInterval``s, and any read failure returns ``None`` so the
poll reports ``read_failed`` instead of raising (R-INT-7 / P7).
"""

import logging
from collections.abc import Callable
from datetime import UTC, datetime

from app.integrations import senders
from app.integrations.google_calendar import freebusy, refresh_access_token
from app.observability import current_trace_id, new_trace
from app.repository.jobs import try_advisory_lock
from app.service.booking import load_google_credentials
from app.service.busy_cache import BusyInterval
from app.service.busy_time import BusyReader, BusyTimePoll, poll
from app.service.google_connection import mark_revoked

logger = logging.getLogger(__name__)

_JOB_NAME = "busy_time"

BusyReaderFactory = Callable[[], BusyReader]

_reader_factory: BusyReaderFactory | None = None


def register_busy_reader_factory(factory: BusyReaderFactory) -> None:
    """Wire the process's ``BusyReaderFactory`` into the module registry (S-015, S2).

    Called once per process by ``app.jobs.wiring.register_senders``; ``run`` reads it
    to build the reader it passes to ``poll``.
    """
    global _reader_factory
    _reader_factory = factory


def make_busy_reader_factory(
    *,
    database_url: str,
    encryption_key: str,
    client_id: str,
    client_secret: str,
) -> BusyReaderFactory:
    """Return a ``BusyReaderFactory`` that builds one ``BusyReader`` per call (one run).

    Each call loads the decrypted Google credentials; ``None`` (not connected) yields a
    reader that always returns ``None`` (unavailable) with no network call. Otherwise the
    access token is refreshed once and the reader closes over the ``calendar_id`` and the
    fresh token, mapping ``freebusy``'s integration intervals onto the cache's
    ``BusyInterval``s; any read failure returns ``None`` (counted, cache untouched).
    """

    def factory() -> BusyReader:
        credentials = load_google_credentials(database_url, encryption_key)
        if credentials is None:
            return lambda time_min, time_max: None

        try:
            access_token = refresh_access_token(
                refresh_token=credentials.refresh_token,
                client_id=client_id,
                client_secret=client_secret,
            ).access_token
        except senders.GrantRevoked:
            # S-025 S4: the poll's token refresh is a detection point; record the revoked
            # connection once (owner alert enqueued) and degrade to the unavailable reader.
            mark_revoked(
                database_url,
                now=datetime.now(UTC),
                trace_id=current_trace_id(),
            )
            return lambda time_min, time_max: None

        def reader(time_min: datetime, time_max: datetime) -> list[BusyInterval] | None:
            try:
                intervals = freebusy(
                    calendar_id=credentials.calendar_id,
                    access_token=access_token,
                    time_min=time_min,
                    time_max=time_max,
                )
            except Exception:  # noqa: BLE001 - a read failure is one counted miss, never a halt
                return None
            return [BusyInterval(start=interval.start, end=interval.end) for interval in intervals]

        return reader

    return factory


def run(database_url: str, now: datetime) -> BusyTimePoll:
    """The P7 5-minute poll: build a reader and delegate to ``poll`` under the lock.

    Starts its own trace, takes the ``busy_time`` advisory lock, and when another
    process already holds it logs "skipped" and returns an all-zero ``BusyTimePoll``.
    Otherwise it builds the reader from the registered factory and runs one poll, then
    logs one ``info`` line with the counts.
    """
    new_trace()
    with try_advisory_lock(database_url, _JOB_NAME) as acquired:
        if not acquired:
            logger.info(
                "busy_time skipped: already running",
                extra={"layer": "jobs", "event": "job"},
            )
            return BusyTimePoll()

        factory = _reader_factory
        reader = factory() if factory is not None else (lambda time_min, time_max: None)
        result = poll(database_url, reader, now)

        logger.info(
            "busy_time run: checked=%d flagged=%d read_failed=%s",
            result.checked,
            result.flagged,
            result.read_failed,
            extra={"layer": "jobs", "event": "busy_time_run"},
        )
        return result
