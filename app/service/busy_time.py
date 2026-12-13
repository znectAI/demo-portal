"""Busy-time poll service (S-015, S1): ``flag_affected`` and ``poll`` (UC-005.AC5, P7).

The 4-minute poll refreshes the database-backed free/busy cache for the next
``BUSY_WINDOW`` (ADR-004, built in S-008) and compares each still-upcoming Booked
appointment against the fresh intervals. ``freebusy`` merges overlapping and back-to-back
events into one span and returns no event ids, so a busy interval *fully covered by the
combined times of the Booked appointments with a ``google_event_id``* is ignored (their
own synced events); any not-covered interval flags **every** Booked appointment it
overlaps — no auto-cancel, no email (C-4). A reader that returns ``None`` means the read
failed: ``read_failed`` is set and neither the cache nor the flags change (R-INT-7).

The service owns only service/repository types (P-ADR-006): no ``sqlalchemy`` import —
the ``reader`` is a plain ``Callable`` the job layer builds from
``app.integrations.google_calendar``.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from app.canonical.enums import AppointmentStatus
from app.canonical.models import Appointment
from app.repository import db
from app.repository.appointments import load_booked_upcoming, mark_flagged
from app.service.busy_cache import BusyInterval, BusyTimeCache

# INV-2 / P7: the poll covers the next 30 days, matching the slot-list window.
BUSY_WINDOW = timedelta(days=30)

# ``(time_min, time_max)`` → fresh intervals, or ``None`` when the read is unavailable.
BusyReader = Callable[[datetime, datetime], list[BusyInterval] | None]


@dataclass(frozen=True)
class BusyTimePoll:
    """The outcome of one poll run: the read result and how many rows were handled."""

    read_failed: bool = False
    checked: int = 0
    flagged: int = 0


def _merged_own_spans(appointments: Sequence[Appointment]) -> list[BusyInterval]:
    """Merge the ``[start_time, end_time]`` spans of ``google_event_id`` appointments.

    Overlapping *and adjacent* spans (``next.start <= current.end``) collapse into one,
    mirroring how ``freebusy`` collapses back-to-back events into a single busy interval.
    """
    spans = sorted(
        (a.start_time, a.end_time) for a in appointments if a.google_event_id is not None
    )
    merged: list[BusyInterval] = []
    for start, end in spans:
        if merged and start <= merged[-1].end:
            previous = merged[-1]
            merged[-1] = BusyInterval(previous.start, max(previous.end, end))
        else:
            merged.append(BusyInterval(start, end))
    return merged


def _fully_covered(interval: BusyInterval, merged: Sequence[BusyInterval]) -> bool:
    """True when some own-event span contains the whole busy interval."""
    return any(m.start <= interval.start and m.end >= interval.end for m in merged)


def flag_affected(
    appointments: Sequence[Appointment],
    busy: Sequence[BusyInterval],
) -> list[str]:
    """Return the references of every Booked appointment touched by a busy change.

    A busy interval is a candidate flag when it is *not* fully covered by the merged spans
    of the appointments that carry a ``google_event_id`` (the free/busy result already
    contains their own synced events). Each such interval flags every Booked appointment it
    overlaps (``start_time < interval.end and end_time > interval.start``); non-Booked
    rows are ignored. References come back in appointment order, de-duped.
    """
    merged = _merged_own_spans(appointments)
    not_covered = [interval for interval in busy if not _fully_covered(interval, merged)]

    references: list[str] = []
    seen: set[str] = set()
    for appointment in appointments:
        if appointment.status != AppointmentStatus.BOOKED:
            continue
        overlapped = any(
            appointment.start_time < interval.end and appointment.end_time > interval.start
            for interval in not_covered
        )
        if overlapped and appointment.reference not in seen:
            seen.add(appointment.reference)
            references.append(appointment.reference)
    return references


def poll(database_url: str, reader: BusyReader, now: datetime) -> BusyTimePoll:
    """Run one busy-time poll over the Booked, still-upcoming appointments (S-015).

    Loads the candidates via ``load_booked_upcoming`` (Booked + ``start_time >= now``),
    then asks ``reader`` for the whole ``now .. now + BUSY_WINDOW`` span. A ``None`` result
    reports ``read_failed`` and leaves both the cache stamp and every flag untouched
    (R-INT-7); otherwise the fresh intervals replace the cache and each affected reference
    is flagged in its own transaction, so one failing row never stops the run (P7). No
    email rows are written (C-4).
    """
    with db.transaction(database_url) as conn:
        appointments = load_booked_upcoming(conn, now)

    busy = reader(now, now + BUSY_WINDOW)
    if busy is None:
        return BusyTimePoll(read_failed=True, checked=len(appointments), flagged=0)

    BusyTimeCache(database_url).put(busy, now)
    references = flag_affected(appointments, busy)
    for reference in references:
        with db.transaction(database_url) as conn:
            mark_flagged(conn, reference)

    return BusyTimePoll(read_failed=False, checked=len(appointments), flagged=len(references))
