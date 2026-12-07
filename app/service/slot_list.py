"""Slot-list service (S-008): compute the offerable slot grid, filter it, load settings.

``compute_slots`` is pure: given the business time zone, the slot length and a local
``now``, it walks the half-hour grid (R-RULE-2) from ``now + 2h`` (rounded up to the
hour/half-hour) to the ``now + 30 days`` start boundary (INV-2), drops any slot that
overlaps a busy interval (working hours, breaks and blocked dates arrive as busy
intervals, C-2), and returns the survivors chronologically as UTC ``Slot`` pairs.

``get_settings`` reads the seeded row through the repository and surfaces its absence as
``SettingsNotFound``; ``list_slots`` wires the two together. The service never imports
the database libraries (P-ADR-006 rule 4).
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from app.canonical.models import Settings
from app.repository import db
from app.repository import settings as settings_repo
from app.repository.appointments import load_booked_intervals
from app.service.busy_cache import BusyInterval
from app.service.times import local_to_utc

# INV-2 / R-RULE-2: a 2-hour lead, a rolling 30-day window and a half-hour grid.
_LEAD_HOURS = 2
_WINDOW_DAYS = 30
_GRID_MINUTES = 30


class SettingsNotFound(Exception):
    """The ``settings`` table has no seed row, so the slot grid cannot be computed."""


@dataclass(frozen=True)
class Slot:
    """One offerable slot, both bounds aware UTC instants."""

    start_time: datetime
    end_time: datetime


def _round_up_to_half_hour(local: datetime) -> datetime:
    """Round a naive local datetime up to the next hour/half-hour boundary."""
    minutes = local.hour * 60 + local.minute
    if local.second or local.microsecond:
        minutes += 1
    rounded = ((minutes + _GRID_MINUTES - 1) // _GRID_MINUTES) * _GRID_MINUTES
    if rounded >= 24 * 60:
        return (local + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return local.replace(hour=rounded // 60, minute=rounded % 60, second=0, microsecond=0)


def compute_slots(
    *,
    timezone: str,
    slot_length_minutes: int,
    now: datetime,
    busy: Sequence[BusyInterval] = (),
) -> list[Slot]:
    """Compute the offerable slot grid from a local ``now``.

    Earliest = ``now + 2h`` rounded up to the hour/half-hour; latest = ``now + 30 days``
    (start boundary only, INV-2). Candidates step every 30 minutes (R-RULE-2) and each
    ``[start, start + slot]`` is converted to UTC via the DST-aware ``local_to_utc``; any
    slot overlapping a busy interval is dropped. Returns UTC ``Slot`` pairs in
    chronological order.
    """
    earliest = _round_up_to_half_hour(now + timedelta(hours=_LEAD_HOURS))
    latest = now + timedelta(days=_WINDOW_DAYS)

    slots: list[Slot] = []
    start = earliest
    while start < latest:
        end = start + timedelta(minutes=slot_length_minutes)
        start_utc = local_to_utc(start, timezone)
        end_utc = local_to_utc(end, timezone)
        if not any(start_utc < b.end and end_utc > b.start for b in busy):
            slots.append(Slot(start_time=start_utc, end_time=end_utc))
        start = start + timedelta(minutes=_GRID_MINUTES)
    return slots


def get_settings(database_url: str) -> Settings:
    """Return the seeded ``Settings`` row, raising ``SettingsNotFound`` when absent."""
    with db.transaction(database_url) as conn:
        model = settings_repo.load_settings(conn)
    if model is None:
        raise SettingsNotFound("no settings row has been seeded")
    return model


def list_slots(database_url: str, now: datetime, busy: Sequence[BusyInterval] = ()) -> list[Slot]:
    """Load the settings row, merge Booked intervals into ``busy``, then compute the grid.

    Booked slots drop out of the offer list (server half of UC-001.AC2/AC5): the Booked
    ``(start, end)`` pairs inside the window are added to any caller-supplied busy
    intervals before ``compute_slots`` filters on overlap. ``now`` is a naive local
    datetime (the same wall clock ``compute_slots`` expects).
    """
    settings = get_settings(database_url)
    since = local_to_utc(now, settings.business_timezone)
    until = local_to_utc(now + timedelta(days=_WINDOW_DAYS), settings.business_timezone)
    with db.transaction(database_url) as conn:
        booked = load_booked_intervals(conn, since, until)

    busy_intervals = list(busy)
    busy_intervals.extend(BusyInterval(start=start, end=end) for start, end in booked)
    return compute_slots(
        timezone=settings.business_timezone,
        slot_length_minutes=settings.slot_length_minutes,
        now=now,
        busy=busy_intervals,
    )
