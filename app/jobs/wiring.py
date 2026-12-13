"""Shared sender composition (S-027): the one place outbox senders are wired.

``register_senders`` builds the outbox's channel senders from the typed ``Settings`` and
registers them in :mod:`app.jobs.outbox`. ``app.main.create_app`` and the job entry points
(:mod:`app.jobs.daily_update`, :mod:`app.jobs.scheduler`) all call it, so the email channel
(``EMAIL_CHANNEL``) is registered exactly once per process instead of each entry point
duplicating the ``EmailServiceSender`` construction.
"""

from app.config import Settings
from app.integrations import senders
from app.integrations.email_service import EMAIL_CHANNEL, EmailServiceSender
from app.integrations.google_calendar import (
    GOOGLE_CALENDAR_CHANNEL,
    GoogleCalendarEventSender,
    refresh_access_token,
)
from app.jobs import busy_time, event_status
from app.jobs.outbox import register_sender, register_sync
from app.service.booking import load_google_credentials
from app.service.calendar_sync import CalendarSyncHandler


def register_senders(settings: Settings) -> None:
    """Wire the outbox channel senders built from ``settings``.

    The email channel (S-005) and the Google Calendar channel with its sync handler (S-011).
    The scheduler process calls this too, so a Google row drained there has its sender and its
    Synced/Failed bookkeeping, not only the API process. The access-token callable loads the
    decrypted refresh token and refreshes it per send; a not-connected connection is a
    retryable (``TemporaryFailure``) state, so the row stays Pending and the sync handler still
    drives the owner's 1-hour and final alerts.
    """
    register_sender(
        EMAIL_CHANNEL,
        EmailServiceSender(
            api_key=settings.email_api_key.get_secret_value(),
            base_url=settings.email_api_base_url,
            database_url=settings.database_url,
        ),
    )

    def google_access_token() -> str:
        creds = load_google_credentials(
            settings.database_url,
            settings.encryption_key.get_secret_value(),
        )
        if creds is None:
            raise senders.TemporaryFailure("Google Calendar is not connected")
        return refresh_access_token(
            refresh_token=creds.refresh_token,
            client_id=settings.google_client_id,
            client_secret=settings.google_client_secret.get_secret_value(),
        ).access_token

    register_sender(
        GOOGLE_CALENDAR_CHANNEL,
        GoogleCalendarEventSender(get_access_token=google_access_token),
    )
    register_sync(
        GOOGLE_CALENDAR_CHANNEL,
        CalendarSyncHandler(database_url=settings.database_url),
    )
    event_status.register_reader_factory(
        event_status.make_reader_factory(
            database_url=settings.database_url,
            encryption_key=settings.encryption_key.get_secret_value(),
            client_id=settings.google_client_id,
            client_secret=settings.google_client_secret.get_secret_value(),
        )
    )
    busy_time.register_busy_reader_factory(
        busy_time.make_busy_reader_factory(
            database_url=settings.database_url,
            encryption_key=settings.encryption_key.get_secret_value(),
            client_id=settings.google_client_id,
            client_secret=settings.google_client_secret.get_secret_value(),
        )
    )
