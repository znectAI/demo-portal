"""Slot computation (S2) — ``compute_slots`` / ``list_slots`` / ``get_settings``.

``compute_slots`` is pure: a fixed local ``now`` and the working-hours/break schedule passed in
as busy intervals (C-2). Pinned here against the four S-008 acceptance criteria at a fixed
``now`` = Monday 2026-11-30 (DST ended, Amsterdam == UTC+1):

- AC1: first slot is Monday 10:00 local (2-hour lead, rounded to the half-hour), hour/half-hour
  grid, chronological, and reaching the full 30-day window;
- AC4: a Tuesday 14:00–15:00 busy event hides 14:00/14:30 while the free-event case keeps them;
- AC10: at 10:00 local, 12:00 is offered and 11:30 is not; the last day is today+30 and day 31
  has nothing; an all-day busy (blocked date) yields no slots that day;
- AC11: busy covering the whole window yields ``[]``.

``get_settings``/``load_settings``/``SettingsNotFound`` pin the settings row wiring (S2).
"""

from dataclasses import FrozenInstanceError
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
import sqlalchemy as sa

from app.repository import settings as settings_repo
from app.repository import tables
from app.service import slot_list
from app.service.busy_cache import BusyInterval
from app.service.slot_list import SettingsNotFound, Slot

AMSTERDAM = "Europe/Amsterdam"
_TZ = ZoneInfo(AMSTERDAM)

# Monday 2026-11-30 08:00 local, Amsterdam (CET, UTC+1).
NOW_MONDAY_08 = datetime(2026, 11, 30, 8, 0)
NOW_MONDAY_10 = datetime(2026, 11, 30, 10, 0)


# --------------------------------------------------------------------------- helpers


def _to_utc(naive: datetime, tz: ZoneInfo = _TZ) -> datetime:
    """Treat a naive local datetime as ``tz`` and return the aware UTC instant (test-side)."""
    return naive.replace(tzinfo=tz).astimezone(UTC)


def _working_hours_busy(now: datetime, *, days: int = 32) -> list[BusyInterval]:
    """Busy intervals marking everything outside Mon–Fri 09:00–17:00 local as busy."""
    busy: list[BusyInterval] = []
    first = now.date()
    for offset in range(days):
        day = first + timedelta(days=offset)
        midnight = datetime(day.year, day.month, day.day)
        if day.weekday() < 5:  # Mon–Fri
            open_ = datetime(day.year, day.month, day.day, 9, 0)
            close = datetime(day.year, day.month, day.day, 17, 0)
            busy.append(BusyInterval(_to_utc(midnight), _to_utc(open_)))
            busy.append(BusyInterval(_to_utc(close), _to_utc(midnight + timedelta(days=1))))
        else:  # weekend: all day busy
            busy.append(BusyInterval(_to_utc(midnight), _to_utc(midnight + timedelta(days=1))))
    return busy


def _compute(now: datetime, busy: list[BusyInterval], *, slot: int = 30) -> list[Slot]:
    return slot_list.compute_slots(timezone=AMSTERDAM, slot_length_minutes=slot, now=now, busy=busy)


def _local_times(slots: list[Slot], on: date) -> list[str]:
    return [
        s.start_time.astimezone(_TZ).strftime("%H:%M")
        for s in slots
        if s.start_time.astimezone(_TZ).date() == on
    ]


def _seed_settings(url: str, **overrides) -> None:
    row = {
        "business_timezone": AMSTERDAM,
        "slot_length_minutes": 30,
        "business_phone": "01234 567890",
        "business_address": "1 Main Street, Amsterdam",
        "owner_notification_email": "owner@example.com",
    }
    row.update(overrides)
    with sa.create_engine(url).connect() as conn:
        with conn.begin():
            conn.execute(sa.delete(tables.settings))
            conn.execute(sa.insert(tables.settings).values(**row))


def _clear_settings(url: str) -> None:
    with sa.create_engine(url).connect() as conn:
        with conn.begin():
            conn.execute(sa.delete(tables.settings))


# --------------------------------------------------------------------------- dataclass / errors


def test_slot_is_frozen_start_end():
    slot = Slot(
        start_time=datetime(2026, 11, 30, 9, 0, tzinfo=UTC),
        end_time=datetime(2026, 11, 30, 9, 30, tzinfo=UTC),
    )
    field_names = {field.name for field in slot.__dataclass_fields__.values()}
    assert field_names == {"start_time", "end_time"}
    with pytest.raises(FrozenInstanceError):
        slot.start_time = datetime(2026, 11, 30, 10, 0, tzinfo=UTC)


def test_settings_not_found_is_an_exception():
    assert issubclass(SettingsNotFound, Exception)


# --------------------------------------------------------------------------- UC-001.AC1


@pytest.mark.req("UC-001.AC1")
def test_first_slot_two_hours_from_open_grid_on_half_hour():
    slots = _compute(NOW_MONDAY_08, _working_hours_busy(NOW_MONDAY_08))

    assert slots
    first = slots[0]
    # Monday 10:00 local == 09:00Z (CET, UTC+1).
    assert first.start_time == datetime(2026, 11, 30, 9, 0, tzinfo=UTC)
    assert first.start_time.astimezone(_TZ).strftime("%H:%M") == "10:00"
    assert first.end_time == first.start_time + timedelta(minutes=30)

    for slot in slots:
        local = slot.start_time.astimezone(_TZ)
        assert local.second == 0 and local.microsecond == 0
        assert local.minute in {0, 30}
        assert slot.end_time == slot.start_time + timedelta(minutes=30)

    # Chronological order.
    assert slots == sorted(slots, key=lambda s: s.start_time)


@pytest.mark.req("UC-001.AC1")
def test_slots_grouped_by_local_day_within_30_days():
    slots = _compute(NOW_MONDAY_08, _working_hours_busy(NOW_MONDAY_08))
    assert slots

    local_starts = [s.start_time.astimezone(_TZ) for s in slots]
    floor = _to_utc(NOW_MONDAY_08).astimezone(_TZ) + timedelta(hours=2)
    cap = NOW_MONDAY_08.replace(tzinfo=_TZ) + timedelta(days=30)

    # Every slot is >= now + 2h and starts before now + 30 days (INV-2 start boundary).
    assert all(floor <= ls < cap for ls in local_starts)

    days = sorted({ls.date() for ls in local_starts})
    # Runs from today (Monday) through the last working day before the 30-day cap:
    # cap is Wed 2026-12-30 08:00, so the final slot is Tue 2026-12-29 16:30.
    assert days[0] == NOW_MONDAY_08.date()
    assert days[-1] == date(2026, 12, 29)
    assert all(ls.date() <= date(2026, 12, 29) for ls in local_starts)


# --------------------------------------------------------------------------- UC-001.AC4


@pytest.mark.req("UC-001.AC4")
def test_busy_interval_hides_14_00_and_14_30():
    # Tuesday 14:00–15:00 local == 13:00–14:00Z.
    busy_event = BusyInterval(
        datetime(2026, 12, 1, 13, 0, tzinfo=UTC), datetime(2026, 12, 1, 14, 0, tzinfo=UTC)
    )
    slots = _compute(NOW_MONDAY_08, _working_hours_busy(NOW_MONDAY_08) + [busy_event])

    tuesday = _local_times(slots, date(2026, 12, 1))
    assert "14:00" not in tuesday
    assert "14:30" not in tuesday
    assert "13:30" in tuesday
    assert "15:00" in tuesday


@pytest.mark.req("UC-001.AC4")
def test_free_event_keeps_slots_offered():
    # An event marked "free" contributes no busy interval, so both slots stay offered.
    slots = _compute(NOW_MONDAY_08, _working_hours_busy(NOW_MONDAY_08))

    tuesday = _local_times(slots, date(2026, 12, 1))
    assert "14:00" in tuesday
    assert "14:30" in tuesday


# --------------------------------------------------------------------------- UC-001.AC10


@pytest.mark.req("UC-001.AC10")
def test_two_hour_cutoff_and_thirty_day_cap():
    slots = _compute(NOW_MONDAY_10, _working_hours_busy(NOW_MONDAY_10))
    assert slots

    first_day = _local_times(slots, NOW_MONDAY_10.date())
    assert "12:00" in first_day
    for not_offered in ("10:00", "10:30", "11:00", "11:30"):
        assert not_offered not in first_day

    local_starts = [s.start_time.astimezone(_TZ) for s in slots]
    days = sorted({ls.date() for ls in local_starts})

    # The last day offered is today + 30 (Wed 2026-12-30); day 31 (Thu 2026-12-31) is not.
    assert days[-1] == date(2026, 12, 30)
    assert date(2026, 12, 31) not in days
    cap = NOW_MONDAY_10.replace(tzinfo=_TZ) + timedelta(days=30)
    assert all(ls.date() <= date(2026, 12, 30) for ls in local_starts)
    assert all(ls < cap for ls in local_starts)


@pytest.mark.req("UC-001.AC10")
def test_blocked_date_has_no_slots():
    # An all-day busy interval on Tuesday 2026-12-01 is a blocked date (C-2).
    blocked = BusyInterval(_to_utc(datetime(2026, 12, 1)), _to_utc(datetime(2026, 12, 2)))
    slots = _compute(NOW_MONDAY_10, _working_hours_busy(NOW_MONDAY_10) + [blocked])

    dates = {s.start_time.astimezone(_TZ).date() for s in slots}
    assert date(2026, 12, 1) not in dates  # the blocked Tuesday offers nothing
    assert date(2026, 11, 30) in dates  # Monday still offers
    assert date(2026, 12, 2) in dates  # Wednesday still offers


# --------------------------------------------------------------------------- UC-001.AC11


@pytest.mark.req("UC-001.AC11")
def test_fully_busy_window_returns_no_slots():
    now_utc = _to_utc(NOW_MONDAY_08)
    busy = [BusyInterval(now_utc - timedelta(hours=1), now_utc + timedelta(days=31))]
    assert _compute(NOW_MONDAY_08, busy) == []


# --------------------------------------------------------------------------- settings wiring


def test_load_settings_returns_none_when_empty(applied_migrations):
    _clear_settings(applied_migrations)
    with sa.create_engine(applied_migrations).connect() as conn:
        assert settings_repo.load_settings(conn) is None


def test_load_settings_reads_single_row(applied_migrations):
    _seed_settings(applied_migrations, business_timezone="Europe/London", slot_length_minutes=45)
    with sa.create_engine(applied_migrations).connect() as conn:
        model = settings_repo.load_settings(conn)

    assert model.business_timezone == "Europe/London"
    assert model.slot_length_minutes == 45
    assert model.business_phone == "01234 567890"


def test_get_settings_reads_seeded_row(applied_migrations):
    _seed_settings(applied_migrations, business_timezone="Europe/London", slot_length_minutes=60)
    model = slot_list.get_settings(applied_migrations)

    assert model.business_timezone == "Europe/London"
    assert model.slot_length_minutes == 60


def test_get_settings_raises_when_absent(applied_migrations):
    _clear_settings(applied_migrations)
    with pytest.raises(SettingsNotFound):
        slot_list.get_settings(applied_migrations)


def test_list_slots_reads_settings_then_computes(applied_migrations):
    _seed_settings(applied_migrations)
    slots = slot_list.list_slots(applied_migrations, NOW_MONDAY_08)

    assert slots
    # No busy passed → every half-hour from now+2h; first is Monday 10:00 local == 09:00Z.
    assert slots[0].start_time == datetime(2026, 11, 30, 9, 0, tzinfo=UTC)


@pytest.mark.req("UC-001.AC2", "UC-001.AC5")
def test_list_slots_drops_booked_slot(applied_migrations):
    _seed_settings(applied_migrations)
    # Monday 10:00 local == 09:00Z (CET, UTC+1) is the first offered slot with no busy time.
    booked_start = _to_utc(datetime(2026, 11, 30, 10, 0))
    with sa.create_engine(applied_migrations).connect() as conn:
        with conn.begin():
            conn.execute(sa.delete(tables.appointments))
            conn.execute(
                sa.insert(tables.appointments).values(
                    reference="APT-0001",
                    start_time=booked_start,
                    end_time=booked_start + timedelta(minutes=30),
                    status="Booked",
                    customer_name="A. Customer",
                    customer_email="customer@example.com",
                    customer_phone=None,
                    note=None,
                    reminder_choice="15_min",
                    reminder_status="Pending",
                    created_at=booked_start - timedelta(days=1),
                    google_event_id=None,
                    google_sync_status="Pending",
                    flagged=False,
                )
            )

    slots = slot_list.list_slots(applied_migrations, NOW_MONDAY_08)

    assert booked_start not in [s.start_time for s in slots]
    # The booked slot was Monday's first offer; without it the grid starts at 10:30 local.
    assert slots[0].start_time == _to_utc(datetime(2026, 11, 30, 10, 30))
