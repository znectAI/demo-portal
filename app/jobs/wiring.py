"""Shared sender composition (S-027): the one place outbox senders are wired.

``register_senders`` builds the outbox's channel senders from the typed ``Settings`` and
registers them in :mod:`app.jobs.outbox`. ``app.main.create_app`` and the job entry points
(:mod:`app.jobs.daily_update`, :mod:`app.jobs.scheduler`) all call it, so the email channel
(``EMAIL_CHANNEL``) is registered exactly once per process instead of each entry point
duplicating the ``EmailServiceSender`` construction.
"""

from app.config import Settings
from app.integrations.email_service import EMAIL_CHANNEL, EmailServiceSender
from app.jobs.outbox import register_sender


def register_senders(settings: Settings) -> None:
    """Wire the outbox channel senders built from ``settings``.

    The email channel is the only sender today; the Google channel joins later.
    """
    register_sender(
        EMAIL_CHANNEL,
        EmailServiceSender(
            api_key=settings.email_api_key.get_secret_value(),
            base_url=settings.email_api_base_url,
            database_url=settings.database_url,
        ),
    )
