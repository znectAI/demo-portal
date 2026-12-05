"""Email-service outbox sender (P3): POST the mapped email to ``{base_url}/email``.

``EmailServiceSender`` delivers one outbox envelope to the transactional email service over
``httpx``. It sends the mapped ``email`` object as the JSON body under the provider's API key
(``Authorization: Bearer …``), the row's stable ``Idempotency-Key`` and the original
``X-Trace-Id`` (P-ADR-007/X1). Every attempt writes the email log (R-INT-14): a 2xx marks the
row ``Sent``, a 4xx marks it ``Failed`` and raises ``PermanentFailure``, and a timeout/5xx/
connection error marks it ``Failed`` and raises ``TemporaryFailure``. A payload missing its
envelope fields (``type``/``recipient``/``scheduled_time``/``email``) is rejected before any
HTTP call as a ``PermanentFailure``.

Only integrations imports ``httpx`` (P-ADR-006 rule 4): this module records the attempt
through the repository rather than touching the database itself.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import httpx

from app.canonical.enums import EmailLogType
from app.integrations import senders
from app.repository import email_log

EMAIL_CHANNEL = "email"


@dataclass(frozen=True)
class _Envelope:
    """The outbox envelope fields the sender records on each attempt."""

    type: EmailLogType
    appointment_reference: str | None
    recipient: str
    scheduled_time: datetime
    email: Mapping[str, Any]


class EmailServiceSender:
    """Send an email through the transactional email service (P3)."""

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str,
        database_url: str,
        client: httpx.Client | None = None,
    ) -> None:
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._database_url = database_url
        self._client = client if client is not None else httpx.Client()

    def send(self, *, payload: Mapping[str, Any], idempotency_key: str, trace_id: str) -> None:
        """Deliver ``payload`` under ``idempotency_key``/``trace_id``; see module docstring."""
        envelope = self._envelope(payload)

        try:
            response = self._client.post(
                f"{self._base_url}/email",
                headers={
                    "Authorization": f"Bearer {self._api_key}",
                    "Idempotency-Key": idempotency_key,
                    "X-Trace-Id": trace_id,
                },
                json=envelope.email,
            )
        except httpx.RequestError as exc:
            self._record_failed(envelope, trace_id)
            raise senders.TemporaryFailure(f"email send failed: {exc}") from exc

        if response.is_success:
            self._record_sent(envelope, trace_id)
            return None

        if response.is_client_error:
            self._record_failed(envelope, trace_id)
            raise senders.PermanentFailure(
                f"email service rejected the send: HTTP {response.status_code}"
            )

        self._record_failed(envelope, trace_id)
        raise senders.TemporaryFailure(f"email service unavailable: HTTP {response.status_code}")

    def _envelope(self, payload: Mapping[str, Any]) -> _Envelope:
        """Validate and unwrap the outbox envelope; missing fields → ``PermanentFailure``."""
        raw_type = payload.get("type")
        if raw_type is None:
            raise senders.PermanentFailure("email payload is missing its 'type'")
        try:
            email_type = EmailLogType(raw_type)
        except ValueError as exc:
            raise senders.PermanentFailure(
                f"email payload has an unknown 'type' {raw_type!r}"
            ) from exc

        recipient = payload.get("recipient")
        if not recipient:
            raise senders.PermanentFailure("email payload is missing its 'recipient'")

        scheduled_raw = payload.get("scheduled_time")
        if not scheduled_raw:
            raise senders.PermanentFailure("email payload is missing its 'scheduled_time'")
        try:
            scheduled_time = datetime.fromisoformat(scheduled_raw)
        except (TypeError, ValueError) as exc:
            raise senders.PermanentFailure(
                f"email payload has an invalid 'scheduled_time' {scheduled_raw!r}"
            ) from exc

        email_body = payload.get("email")
        if not isinstance(email_body, Mapping):
            raise senders.PermanentFailure("email payload is missing its 'email' body")

        return _Envelope(
            type=email_type,
            appointment_reference=payload.get("appointment_reference"),
            recipient=str(recipient),
            scheduled_time=scheduled_time,
            email=email_body,
        )

    def _record_sent(self, envelope: _Envelope, trace_id: str) -> None:
        email_log.record_sent(
            self._database_url,
            type=envelope.type,
            appointment_reference=envelope.appointment_reference,
            recipient=envelope.recipient,
            scheduled_time=envelope.scheduled_time,
            trace_id=trace_id,
            now=datetime.now(UTC),
        )

    def _record_failed(self, envelope: _Envelope, trace_id: str) -> None:
        email_log.record_failed(
            self._database_url,
            type=envelope.type,
            appointment_reference=envelope.appointment_reference,
            recipient=envelope.recipient,
            scheduled_time=envelope.scheduled_time,
            trace_id=trace_id,
            now=datetime.now(UTC),
        )
