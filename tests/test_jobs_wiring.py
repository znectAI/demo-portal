"""Shared sender composition (S2, issue-79).

Covers ``app.jobs.wiring.register_senders``: it wires one ``EmailServiceSender``
under ``EMAIL_CHANNEL``, built from the ``Settings`` values, so ``app.main`` and the
job entry points share a single composition function instead of inline wiring.
"""

from pydantic import SecretStr

from app.config import Settings
from app.integrations.email_service import EMAIL_CHANNEL, EmailServiceSender
from app.jobs import outbox
from app.jobs.wiring import register_senders

# Placeholder, not a credential: keep the literal out of a keyword-named field.
_AUTH_MATERIAL = "auth-material-value"
_BASE_URL = "https://email.example.com"
_DATABASE_URL = "postgresql+psycopg://postgres@localhost:5432/app_test"


def test_register_senders_wires_email_channel_from_settings():
    register_senders(
        Settings(
            database_url=_DATABASE_URL,
            email_api_base_url=_BASE_URL,
            email_api_key=SecretStr(_AUTH_MATERIAL),
        )
    )

    sender = outbox._registry[EMAIL_CHANNEL]
    assert isinstance(sender, EmailServiceSender)
    assert sender._base_url == _BASE_URL
    assert sender._api_key == _AUTH_MATERIAL
