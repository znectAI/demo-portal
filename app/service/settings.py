"""Owner settings service (S-013): validate, persist and read the booking settings.

``update_settings`` updates the single ``settings`` row — inserting it on the first
save — after validating the slot length (15/30/45/60, R-RULE-9), the notification email
address (a real email address, on every save; EX-WEB-6 / EX-WEB-17) and, on the first
save only, the business time zone (a real IANA zone). The time zone is set once: once a
row exists the stored value is kept regardless of the command's value, so it never
changes after the first save. Every save writes one ``settings_change`` audit row whose
``detail`` is JSON of ``{field: {"old": x, "new": y}}`` for each field that changed.

``get_settings_view`` assembles the three reads the screen needs — the settings row, the
single Google connection and the upcoming-flagged appointment count — from a wall-clock
``now``. The service never imports the database libraries (P-ADR-006 rule 4).
"""

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import email_validator

from app.canonical.enums import AuditEventType
from app.canonical.models import Appointment, GoogleConnection, Settings
from app.repository import audit, db
from app.repository import owner_settings as owner_settings_repo
from app.repository import settings as settings_repo

# R-RULE-9: the only slot lengths an owner may choose (UC-004.AC3).
_SLOT_LENGTH_OPTIONS = (15, 30, 45, 60)


@dataclass(frozen=True)
class SettingsCommand:
    """The editable fields the settings screen submits (canonical snake_case names)."""

    business_timezone: str
    slot_length_minutes: int
    business_phone: str
    business_address: str
    owner_notification_email: str


@dataclass(frozen=True)
class SettingsViewData:
    """The three reads backing the settings screen's full view model."""

    settings: Settings | None
    google_connection: GoogleConnection | None
    flagged_count: int


class InvalidSettings(Exception):
    """The command is not saveable; ``errors`` carries ``(field, code)`` pairs."""

    def __init__(self, errors: list[tuple[str, str]]) -> None:
        super().__init__(f"invalid settings: {errors}")
        self.errors = errors


def _is_valid_timezone(value: str) -> bool:
    """Return ``True`` when ``value`` names a real IANA time zone."""
    if not value:
        return False
    try:
        ZoneInfo(value)
    except (ValueError, KeyError):
        return False
    return True


def _is_valid_email(value: str) -> bool:
    """Return ``True`` when ``value`` is a well-formed email address.

    ``check_deliverability=False`` keeps the check offline — no network or DNS call —
    while still rejecting empty and malformed addresses (R-INT-13 / EX-WEB-6).
    """
    if not value:
        return False
    try:
        email_validator.validate_email(value, check_deliverability=False)
    except email_validator.EmailNotValidError:
        return False
    return True


def list_flagged_appointments(database_url: str, now: datetime) -> list[Appointment]:
    """Return the owner's upcoming flagged appointments (S-015 / EX-WEB-4).

    A thin wrapper over ``owner_settings_repo.load_flagged_upcoming``: the Booked,
    flagged, still-upcoming rows in ``start_time, reference`` order.
    """
    with db.transaction(database_url) as conn:
        return owner_settings_repo.load_flagged_upcoming(conn, now)


def get_settings_view(database_url: str) -> SettingsViewData:
    """Read the settings row, the Google connection and the upcoming flagged count."""
    now = datetime.now(UTC)
    with db.transaction(database_url) as conn:
        settings = settings_repo.load_settings(conn)
        google_connection = owner_settings_repo.load_google_connection(conn)
        flagged_count = owner_settings_repo.count_flagged_upcoming(conn, now)
    return SettingsViewData(
        settings=settings,
        google_connection=google_connection,
        flagged_count=flagged_count,
    )


def update_settings(
    database_url: str,
    actor_email: str,
    command: SettingsCommand,
) -> Settings:
    """Validate and persist the settings, auditing each changed field.

    Raises ``InvalidSettings`` without writing when the slot length is not 15/30/45/60,
    the notification email is empty or not a well-formed address (checked on every save,
    EX-WEB-6 / EX-WEB-17), or, on the first save, the time zone is empty or not a real
    IANA zone. The time zone is set once (R-RULE-9 / UC-004.AC4): a re-save keeps the
    stored zone and never re-validates the command's value for it.
    """
    with db.transaction(database_url) as conn:
        existing = settings_repo.load_settings(conn)

        errors: list[tuple[str, str]] = []
        if command.slot_length_minutes not in _SLOT_LENGTH_OPTIONS:
            errors.append(("slot_length_minutes", "invalid"))
        if not _is_valid_email(command.owner_notification_email):
            errors.append(("owner_notification_email", "invalid_email"))
        if existing is None and not _is_valid_timezone(command.business_timezone):
            errors.append(("business_timezone", "invalid"))
        if errors:
            raise InvalidSettings(errors)

        business_timezone = (
            existing.business_timezone if existing is not None else command.business_timezone
        )
        updated = Settings(
            business_timezone=business_timezone,
            slot_length_minutes=command.slot_length_minutes,
            business_phone=command.business_phone,
            business_address=command.business_address,
            owner_notification_email=command.owner_notification_email,
        )

        if existing is None:
            settings_repo.insert_settings(conn, updated)
        else:
            settings_repo.update_settings(conn, updated)

        old = existing
        fields: tuple[tuple[str, object, object], ...] = (
            (
                "business_timezone",
                old.business_timezone if old else None,
                updated.business_timezone,
            ),
            (
                "slot_length_minutes",
                old.slot_length_minutes if old else None,
                updated.slot_length_minutes,
            ),
            ("business_phone", old.business_phone if old else None, updated.business_phone),
            (
                "business_address",
                old.business_address if old else None,
                updated.business_address,
            ),
            (
                "owner_notification_email",
                old.owner_notification_email if old else None,
                updated.owner_notification_email,
            ),
        )
        changes: dict[str, dict[str, object]] = {}
        for field, old_val, new in fields:
            if old_val != new:
                changes[field] = {"old": old_val, "new": new}
        audit.record(
            conn,
            actor_email=actor_email,
            event_type=AuditEventType.SETTINGS_CHANGE,
            detail=json.dumps(changes),
        )

    return updated
