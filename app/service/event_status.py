"""Event-status poll service (S-016, S3): ``poll`` applies each ``EventRead`` result.

The 5-minute status poll reads each not-ended Synced Booked appointment's stored Google
event through an injected ``Reader`` and turns the result into one of four outcomes: a
``EventDeleted`` (the event is gone in Google) marks the appointment ``Cancelled``,
freeing its slot via the INV-1 partial index; a ``EventPresent`` whose ``start``/``end``
differ from the appointment (exact-instant equality) marks it ``Cancelled`` and adds the
event's new time to the database-backed free/busy cache; an equal ``EventPresent`` is a no-op;
and a ``EventUnavailable`` leaves the appointment untouched and counts one error. Each
row is read and written in its own transaction so one failing item never stops the run
(P7).

The service owns only service/repository types (P-ADR-006): no ``sqlalchemy`` or
``httpx`` import — the reader is a plain ``Callable`` the job layer (S4) builds from
``app.integrations.google_calendar``.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from app.repository import db
from app.repository.appointments import load_synced_booked, mark_cancelled
from app.service.busy_cache import BusyInterval, BusyTimeCache


@dataclass(frozen=True)
class EventDeleted:
    """The Google event is gone (200 ``status=cancelled`` or HTTP 410)."""


@dataclass(frozen=True)
class EventPresent:
    """The Google event is live; ``start``/``end`` are its current UTC instants."""

    start: datetime
    end: datetime


@dataclass(frozen=True)
class EventUnavailable:
    """The event could not be read (network/API error); the appointment is untouched."""


EventRead = EventDeleted | EventPresent | EventUnavailable
Reader = Callable[[str], EventRead]


@dataclass(frozen=True)
class EventStatusPoll:
    """The outcome of one poll run: how many rows were checked and what happened to each."""

    checked: int = 0
    deleted: int = 0
    moved: int = 0
    errors: int = 0


def poll(database_url: str, reader: Reader, now: datetime) -> EventStatusPoll:
    """Run one status poll over the not-ended Synced Booked appointments (S-016).

    Loads the candidates via ``load_synced_booked`` (Booked + Synced + non-null event +
    ``end_time > now``), then applies the ``reader``'s result to each one. A deleted
    event cancels the appointment and frees its slot; a moved event also cancels it and
    adds the event's new ``[start, end]`` to the database-backed busy cache; an unchanged
    event alters nothing; an unavailable read is counted as an error with the
    appointment left as-is. Every row is a separate transaction, so a failing item
    never aborts the rest of the run (P7).
    """
    with db.transaction(database_url) as conn:
        appointments = load_synced_booked(conn, now)

    cache = BusyTimeCache(database_url)
    checked = deleted = moved = errors = 0
    for appointment in appointments:
        checked += 1
        event = reader(appointment.google_event_id)  # type: ignore[arg-type]

        if isinstance(event, EventDeleted):
            with db.transaction(database_url) as conn:
                mark_cancelled(conn, appointment.reference)
            deleted += 1
        elif isinstance(event, EventPresent):
            if (event.start, event.end) != (appointment.start_time, appointment.end_time):
                with db.transaction(database_url) as conn:
                    mark_cancelled(conn, appointment.reference)
                cache.put(
                    (cache.get(now) or []) + [BusyInterval(start=event.start, end=event.end)],
                    now,
                )
                moved += 1
        elif isinstance(event, EventUnavailable):
            errors += 1

    return EventStatusPoll(checked=checked, deleted=deleted, moved=moved, errors=errors)
