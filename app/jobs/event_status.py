"""Event-status poll job (S-016, S4): the 5-minute ``run`` that drives the poll service.

The scheduler (``app.jobs.scheduler``) calls ``run`` every 5 minutes. ``run`` starts its own
trace, takes the ``event_status`` advisory lock (P7 "one run at a time"), and when another
process already holds it logs "skipped" and returns an all-zero ``EventStatusPoll`` without
building a reader or polling. Otherwise it builds a ``Reader`` from the registered factory
(``_reader_factory``) and hands it to :func:`app.service.event_status.poll`, then logs one
``info`` line with the counts.

The reader factory is wired once per process in :mod:`app.jobs.wiring`. ``make_reader_factory``
returns a ``ReaderFactory`` whose each call loads the decrypted Google credentials and, when
connected, refreshes the access token once (per run) and closes over ``calendar_id`` + token;
a not-connected portal short-circuits to an always-``EventUnavailable`` reader with no network
call. The reader maps ``get_event``'s ``EventTime``/``None``/exception onto
``EventPresent``/``EventDeleted``/``EventUnavailable`` so a deleted or moved event never stops
the run (P7).
"""

import logging
from collections.abc import Callable
from datetime import UTC, datetime

from app.integrations import senders
from app.integrations.google_calendar import get_event, refresh_access_token
from app.observability import current_trace_id, new_trace
from app.repository.jobs import try_advisory_lock
from app.service.booking import load_google_credentials
from app.service.event_status import (
    EventDeleted,
    EventPresent,
    EventRead,
    EventStatusPoll,
    EventUnavailable,
    Reader,
    poll,
)
from app.service.google_connection import mark_revoked

logger = logging.getLogger(__name__)

_JOB_NAME = "event_status"

ReaderFactory = Callable[[], Reader]

_reader_factory: ReaderFactory | None = None


def register_reader_factory(factory: ReaderFactory) -> None:
    """Wire the process's ``ReaderFactory`` into the module registry (S-016, S4).

    Called once per process by ``app.jobs.wiring.register_senders``; ``run`` reads it
    to build the reader it passes to ``poll``.
    """
    global _reader_factory
    _reader_factory = factory


def make_reader_factory(
    *,
    database_url: str,
    encryption_key: str,
    client_id: str,
    client_secret: str,
) -> ReaderFactory:
    """Return a ``ReaderFactory`` that builds one ``Reader`` per call (one run).

    Each call loads the decrypted Google credentials; ``None`` (not connected) yields a
    reader that always returns ``EventUnavailable()`` with no network call. Otherwise the
    access token is refreshed once and the reader closes over the ``calendar_id`` and the
    fresh token, translating ``get_event``'s result:
    ``EventTime`` → ``EventPresent``, ``None`` → ``EventDeleted``, any exception →
    ``EventUnavailable`` (counted, appointment untouched).
    """

    def factory() -> Reader:
        credentials = load_google_credentials(database_url, encryption_key)
        if credentials is None:
            return lambda event_id: EventUnavailable()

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
            return lambda event_id: EventUnavailable()

        def reader(event_id: str) -> EventRead:
            try:
                event_time = get_event(
                    calendar_id=credentials.calendar_id,
                    event_id=event_id,
                    access_token=access_token,
                )
            except Exception:  # noqa: BLE001 - a read failure is one counted error, never a halt
                return EventUnavailable()
            if event_time is None:
                return EventDeleted()
            return EventPresent(start=event_time.start, end=event_time.end)

        return reader

    return factory


def run(database_url: str, now: datetime) -> EventStatusPoll:
    """The P7 5-minute poll: build a reader and delegate to ``poll`` under the lock.

    Starts its own trace, takes the ``event_status`` advisory lock, and when another
    process already holds it logs "skipped" and returns an all-zero ``EventStatusPoll``.
    Otherwise it builds the reader from the registered factory and runs one poll, then
    logs one ``info`` line with the counts.
    """
    new_trace()
    with try_advisory_lock(database_url, _JOB_NAME) as acquired:
        if not acquired:
            logger.info(
                "event_status skipped: already running",
                extra={"layer": "jobs", "event": "job"},
            )
            return EventStatusPoll()

        factory = _reader_factory
        reader = factory() if factory is not None else (lambda event_id: EventUnavailable())
        result = poll(database_url, reader, now)

        logger.info(
            "event_status run: checked=%d deleted=%d moved=%d errors=%d",
            result.checked,
            result.deleted,
            result.moved,
            result.errors,
            extra={"layer": "jobs", "event": "event_status_run"},
        )
        return result
