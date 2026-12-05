"""The single DST-aware local→UTC conversion (R-RULE-9, INV-2).

Every later surface — the slot grid, the booking, the reminders, the Google writes — reuses
this one helper, so the wall-clock → instant mapping lives here and here alone. ``ZoneInfo``
applies the *full* IANA rule set, so a naive local time maps through the correct offset on
either side of a DST transition rather than through one fixed +2/+1 guess.
"""

from datetime import UTC, datetime
from zoneinfo import ZoneInfo


def local_to_utc(naive: datetime, timezone: str) -> datetime:
    """Treat ``naive`` as wall-clock time in ``timezone`` and return the aware UTC equivalent.

    The result is a *UTC* ``datetime`` (``utcoffset() == 0``), not merely the same instant
    expressed in another zone: attaching ``timezone`` gives the local instant its real offset,
    ``astimezone(UTC)`` then re-expresses that instant on the UTC timeline.
    """
    zone = ZoneInfo(timezone)
    return naive.replace(tzinfo=zone).astimezone(UTC)
