"""Daily-update counting service (UC-003, S1): local-day boundaries and ``summarize``.

``local_day_bounds`` turns an aware UTC ``now`` into the DST-correct UTC instants of the
previous local day's start, today's start and tomorrow's start in ``timezone`` — reusing
the single DST-aware ``local_to_utc`` helper (R-RULE-9), so a wall-clock midnight maps
through the correct offset on either side of a transition. ``summarize`` counts the four
numbers the daily email shows: created during the previous local calendar day (any status,
cancelled as a separate subset — R-RULE-11), the 7-day average of creations ending at
today's local midnight, and today's scheduled (Booked ``start_time``) appointments.

The service never imports the database libraries (P-ADR-006 rule 4); it talks to the
repository only.
"""

from dataclasses import dataclass
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from app.repository import db
from app.repository.appointments import (
    count_created_between,
    count_created_cancelled_between,
    count_scheduled_between,
)
from app.service.times import local_to_utc

# R-RULE-11: the 7-day average is the creations across the 7 local days ending at
# today's local midnight (the previous day plus the 6 before it), divided by 7.
_AVERAGE_DAYS = 7


@dataclass(frozen=True)
class DailySummary:
    """The four daily-update counts over one previous-local-day window."""

    period_start: datetime  # previous local day 00:00 (UTC)
    period_end: datetime  # today's local 00:00 (UTC)
    booked: int  # created_at in [period_start, period_end), any status
    cancelled: int  # subset of those with status == Cancelled
    seven_day_average: float  # created in the 7 local days ending at period_end, / 7
    scheduled_today: int  # Booked rows with start_time in today's local day


def local_day_bounds(now: datetime, timezone: str) -> tuple[datetime, datetime, datetime]:
    """Return ``(previous_day_start, today_start, tomorrow_start)`` as aware UTC.

    Each bound is the local midnight of its day expressed as a UTC instant, DST-correct:
    ``local_to_utc`` applies the zone's offset *on that date*, so a 23-hour spring-forward
    day maps its midnight through EST while the following days map through EDT.
    """
    local_now = now.astimezone(ZoneInfo(timezone))
    today = local_now.date()

    previous_start = local_to_utc(datetime.combine(today - timedelta(days=1), time.min), timezone)
    today_start = local_to_utc(datetime.combine(today, time.min), timezone)
    tomorrow_start = local_to_utc(datetime.combine(today + timedelta(days=1), time.min), timezone)
    return previous_start, today_start, tomorrow_start


def summarize(database_url: str, now: datetime, timezone: str) -> DailySummary:
    """Count the daily-update numbers for the previous local calendar day at ``now``.

    ``now`` is an aware UTC instant; ``timezone`` is the business time zone string, so the
    dividing midnight is the business's local one, not the caller's. The 7-day window is the
    previous local day plus the six before it, all creations counted regardless of status.
    """
    previous_start, today_start, tomorrow_start = local_day_bounds(now, timezone)
    seven_day_start = previous_start - timedelta(days=_AVERAGE_DAYS - 1)

    with db.transaction(database_url) as conn:
        booked = count_created_between(conn, previous_start, today_start)
        cancelled = count_created_cancelled_between(conn, previous_start, today_start)
        seven_day_total = count_created_between(conn, seven_day_start, today_start)
        scheduled_today = count_scheduled_between(conn, today_start, tomorrow_start)

    return DailySummary(
        period_start=previous_start,
        period_end=today_start,
        booked=booked,
        cancelled=cancelled,
        seven_day_average=seven_day_total / _AVERAGE_DAYS,
        scheduled_today=scheduled_today,
    )
