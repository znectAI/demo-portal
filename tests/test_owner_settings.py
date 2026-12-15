"""Owner settings service (S1) — ``update_settings`` / ``get_settings_view``.

Covers S-013's service interface: ``update_settings`` inserts the single settings row then
updates it, keeps the stored ``business_timezone`` once set (the "set once" rule,
R-RULE-9), records one ``settings_change`` audit row per save with a
``{field: {"old": x, "new": y}}`` detail, and rejects an invalid slot length or time zone
with ``InvalidSettings`` carrying the ``(field, code)`` pairs. ``get_settings_view`` reads
the settings row, the single Google connection and the upcoming-flagged appointment count.

``now`` for the flagged count is the wall clock (``get_settings_view`` takes no ``now``), so
the appointments seeded here are placed relative to ``datetime.now(UTC)``.
"""

import json
from datetime import UTC, datetime, timedelta

import pytest
import sqlalchemy as sa

from app.canonical.models import GoogleConnection, Settings
from app.repository import settings as settings_repo
from app.repository import tables
from app.service import settings as settings_service

EMAIL = "owner@example.com"

AMSTERDAM = "Europe/Amsterdam"
LONDON = "Europe/London"

_PHONE = "01234 567890"
_ADDRESS = "1 Main Street, Amsterdam"
_NOTIFY = "owner@example.com"


# ---------------------------------------------------------------- helpers


@pytest.fixture(autouse=True)
def _clean_settings_tables(applied_migrations: str) -> None:
    """Empty the settings-related tables before each test (audit is append-only)."""
    with sa.create_engine(applied_migrations).connect() as conn:
        with conn.begin():
            conn.execute(sa.delete(tables.audit_log))
            conn.execute(sa.delete(tables.appointments))
            conn.execute(sa.delete(tables.google_connection))
            conn.execute(sa.delete(tables.settings))


def _command(**overrides) -> settings_service.SettingsCommand:
    fields = {
        "business_timezone": AMSTERDAM,
        "slot_length_minutes": 30,
        "business_phone": _PHONE,
        "business_address": _ADDRESS,
        "owner_notification_email": _NOTIFY,
    }
    fields.update(overrides)
    return settings_service.SettingsCommand(**fields)


def _seed_settings(url: str, **overrides) -> None:
    row = {
        "business_timezone": AMSTERDAM,
        "slot_length_minutes": 30,
        "business_phone": _PHONE,
        "business_address": _ADDRESS,
        "owner_notification_email": _NOTIFY,
    }
    row.update(overrides)
    with sa.create_engine(url).connect() as conn:
        with conn.begin():
            conn.execute(sa.insert(tables.settings).values(**row))


def _seed_google_connection(url: str, *, status: str = "revoked") -> None:
    with sa.create_engine(url).connect() as conn:
        with conn.begin():
            conn.execute(
                sa.insert(tables.google_connection).values(
                    calendar_id="primary",
                    oauth_refresh_token=None,
                    connection_status=status,
                )
            )


def _seed_appointment(
    url: str,
    reference: str,
    start_time: datetime,
    *,
    flagged: bool = True,
    status: str = "Booked",
) -> None:
    with sa.create_engine(url).connect() as conn:
        with conn.begin():
            conn.execute(
                sa.insert(tables.appointments).values(
                    reference=reference,
                    start_time=start_time,
                    end_time=start_time + timedelta(minutes=30),
                    status=status,
                    customer_name="Test Customer",
                    customer_email="customer@example.com",
                    reminder_choice="15_min",
                    reminder_status="Pending",
                    created_at=start_time - timedelta(hours=3),
                    google_sync_status="Pending",
                    flagged=flagged,
                )
            )


def _audit_rows(url: str) -> list[dict]:
    with sa.create_engine(url).connect() as conn:
        stmt = sa.select(tables.audit_log).order_by(tables.audit_log.c.id)
        return [dict(row) for row in conn.execute(stmt).mappings()]


def _load_settings(url: str) -> Settings | None:
    with sa.create_engine(url).connect() as conn:
        return settings_repo.load_settings(conn)


# ---------------------------------------------------------------- data types


def test_settings_command_has_the_five_canonical_fields():
    command = _command(slot_length_minutes=45)
    assert command.business_timezone == AMSTERDAM
    assert command.slot_length_minutes == 45
    assert command.business_phone == _PHONE
    assert command.business_address == _ADDRESS
    assert command.owner_notification_email == _NOTIFY


def test_invalid_settings_carries_field_code_pairs():
    error = settings_service.InvalidSettings(
        [("slot_length_minutes", "invalid"), ("business_timezone", "invalid")]
    )
    assert error.errors == [("slot_length_minutes", "invalid"), ("business_timezone", "invalid")]


def test_settings_view_data_holds_the_three_reads():
    view = settings_service.SettingsViewData(settings=None, google_connection=None, flagged_count=0)
    assert view.settings is None
    assert view.google_connection is None
    assert view.flagged_count == 0


# ---------------------------------------------------------------- update_settings


def test_update_settings_creates_the_single_row(applied_migrations):
    result = settings_service.update_settings(
        applied_migrations, EMAIL, _command(slot_length_minutes=45)
    )

    assert isinstance(result, Settings)
    assert result.business_timezone == AMSTERDAM
    assert result.slot_length_minutes == 45
    assert result.business_phone == _PHONE
    assert result.business_address == _ADDRESS
    assert result.owner_notification_email == _NOTIFY

    stored = _load_settings(applied_migrations)
    assert stored == result


@pytest.mark.req("UC-004.AC3")
@pytest.mark.parametrize("minutes", [15, 30, 45, 60])
def test_update_settings_accepts_every_allowed_slot_length(applied_migrations, minutes):
    result = settings_service.update_settings(
        applied_migrations, EMAIL, _command(slot_length_minutes=minutes)
    )
    assert result.slot_length_minutes == minutes


def test_update_settings_audits_first_save_with_old_none(applied_migrations):
    settings_service.update_settings(applied_migrations, EMAIL, _command(slot_length_minutes=45))

    rows = _audit_rows(applied_migrations)
    assert len(rows) == 1
    row = rows[0]
    assert row["event_type"] == "settings_change"
    assert row["actor_email"] == EMAIL
    assert json.loads(row["detail"]) == {
        "business_timezone": {"old": None, "new": AMSTERDAM},
        "slot_length_minutes": {"old": None, "new": 45},
        "business_phone": {"old": None, "new": _PHONE},
        "business_address": {"old": None, "new": _ADDRESS},
        "owner_notification_email": {"old": None, "new": _NOTIFY},
    }


def test_update_settings_keeps_timezone_on_re_save_and_audits_changes(applied_migrations):
    settings_service.update_settings(
        applied_migrations,
        EMAIL,
        _command(
            business_timezone=AMSTERDAM,
            slot_length_minutes=30,
            business_phone="before",
            business_address="before",
            owner_notification_email="before@example.com",
        ),
    )

    result = settings_service.update_settings(
        applied_migrations,
        EMAIL,
        _command(
            business_timezone=LONDON,
            slot_length_minutes=45,
            business_phone="after",
            business_address="after",
            owner_notification_email="after@example.com",
        ),
    )

    # The stored time zone is kept (R-RULE-9: set once); the other fields update.
    assert result.business_timezone == AMSTERDAM
    assert result.slot_length_minutes == 45
    assert result.business_phone == "after"
    assert result.business_address == "after"
    assert result.owner_notification_email == "after@example.com"
    assert _load_settings(applied_migrations).business_timezone == AMSTERDAM

    detail = json.loads(_audit_rows(applied_migrations)[1]["detail"])
    assert "business_timezone" not in detail  # never changes after the first save
    assert detail == {
        "slot_length_minutes": {"old": 30, "new": 45},
        "business_phone": {"old": "before", "new": "after"},
        "business_address": {"old": "before", "new": "after"},
        "owner_notification_email": {"old": "before@example.com", "new": "after@example.com"},
    }


@pytest.mark.req("UC-004.AC3")
def test_update_settings_rejects_invalid_slot_length_without_writing(applied_migrations):
    with pytest.raises(settings_service.InvalidSettings) as exc_info:
        settings_service.update_settings(
            applied_migrations, EMAIL, _command(slot_length_minutes=20)
        )

    assert exc_info.value.errors == [("slot_length_minutes", "invalid")]
    assert _load_settings(applied_migrations) is None
    assert _audit_rows(applied_migrations) == []


@pytest.mark.req("UC-004.AC4")
def test_update_settings_rejects_unknown_timezone(applied_migrations):
    with pytest.raises(settings_service.InvalidSettings) as exc_info:
        settings_service.update_settings(
            applied_migrations, EMAIL, _command(business_timezone="Mars/Phobos")
        )

    assert exc_info.value.errors == [("business_timezone", "invalid")]
    assert _load_settings(applied_migrations) is None


@pytest.mark.req("UC-004.AC4")
def test_update_settings_rejects_empty_timezone_on_first_save(applied_migrations):
    with pytest.raises(settings_service.InvalidSettings) as exc_info:
        settings_service.update_settings(applied_migrations, EMAIL, _command(business_timezone=""))

    assert exc_info.value.errors == [("business_timezone", "invalid")]


# --------------------------------------- notification email validation (EX-WEB-6 / EX-WEB-17)


@pytest.mark.req("EX-WEB-6")
def test_ex_web_6_invalid_email_without_at_refused_without_writing(applied_migrations):
    # First save (no settings row yet): a malformed address (no "@") is refused and
    # nothing is written — no settings row, no audit row.
    with pytest.raises(settings_service.InvalidSettings) as exc_info:
        settings_service.update_settings(
            applied_migrations, EMAIL, _command(owner_notification_email="not-an-email")
        )

    assert exc_info.value.errors == [("owner_notification_email", "invalid_email")]
    assert _load_settings(applied_migrations) is None
    assert _audit_rows(applied_migrations) == []


@pytest.mark.req("EX-WEB-6")
def test_ex_web_6_empty_email_refused_without_writing(applied_migrations):
    with pytest.raises(settings_service.InvalidSettings) as exc_info:
        settings_service.update_settings(
            applied_migrations, EMAIL, _command(owner_notification_email="")
        )

    assert exc_info.value.errors == [("owner_notification_email", "invalid_email")]
    assert _load_settings(applied_migrations) is None
    assert _audit_rows(applied_migrations) == []


@pytest.mark.req("EX-WEB-6")
def test_ex_web_6_invalid_email_on_resave_keeps_stored_settings(applied_migrations):
    # The check runs on every save, not just the first: a re-save with a bad address keeps
    # the stored row and records no new audit row.
    _seed_settings(applied_migrations, owner_notification_email="before@example.com")

    with pytest.raises(settings_service.InvalidSettings) as exc_info:
        settings_service.update_settings(
            applied_migrations, EMAIL, _command(owner_notification_email="not-an-email")
        )

    assert exc_info.value.errors == [("owner_notification_email", "invalid_email")]
    stored = _load_settings(applied_migrations)
    assert stored is not None
    assert stored.owner_notification_email == "before@example.com"
    assert _audit_rows(applied_migrations) == []


@pytest.mark.req("EX-WEB-6")
def test_ex_web_6_invalid_email_and_slot_length_report_both_pairs(applied_migrations):
    with pytest.raises(settings_service.InvalidSettings) as exc_info:
        settings_service.update_settings(
            applied_migrations,
            EMAIL,
            _command(slot_length_minutes=20, owner_notification_email="not-an-email"),
        )

    # The errors list order is not part of the contract; assert membership.
    assert set(exc_info.value.errors) == {
        ("slot_length_minutes", "invalid"),
        ("owner_notification_email", "invalid_email"),
    }
    assert _load_settings(applied_migrations) is None
    assert _audit_rows(applied_migrations) == []


@pytest.mark.req("EX-WEB-17")
def test_ex_web_17_mixed_case_email_saves_verbatim(applied_migrations):
    typed = "Owner.Name+Tag@Example.COM"
    result = settings_service.update_settings(
        applied_migrations, EMAIL, _command(owner_notification_email=typed)
    )

    # Stored exactly as typed, never the validator's normalised form.
    assert result.owner_notification_email == typed
    assert _load_settings(applied_migrations).owner_notification_email == typed


# ---------------------------------------------------------------- get_settings_view


def test_get_settings_view_reads_settings_connection_and_flagged_count(applied_migrations):
    _seed_settings(applied_migrations, slot_length_minutes=45)
    _seed_google_connection(applied_migrations, status="revoked")
    now = datetime.now(UTC)
    _seed_appointment(applied_migrations, "APT-FLAGGED-UPCOMING", now + timedelta(days=1))
    _seed_appointment(applied_migrations, "APT-FLAGGED-PAST", now - timedelta(days=1))
    _seed_appointment(applied_migrations, "APT-UNFLAGGED", now + timedelta(days=2), flagged=False)
    _seed_appointment(
        applied_migrations, "APT-CANCELLED", now + timedelta(days=3), status="Cancelled"
    )

    view = settings_service.get_settings_view(applied_migrations)

    assert isinstance(view.settings, Settings)
    assert view.settings.slot_length_minutes == 45
    assert isinstance(view.google_connection, GoogleConnection)
    assert view.google_connection.calendar_id == "primary"
    assert view.google_connection.connection_status == "revoked"
    assert view.flagged_count == 1


def test_get_settings_view_with_nothing_seeded_returns_none_and_zero(applied_migrations):
    view = settings_service.get_settings_view(applied_migrations)

    assert view.settings is None
    assert view.google_connection is None
    assert view.flagged_count == 0
