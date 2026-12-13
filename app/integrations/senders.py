"""Outbox sender contract (P-ADR-004): the integration error hierarchy and ``Sender``.

The integrations layer owns its own error types (P3 / P-ADR-006): ``IntegrationError`` is
the base, ``TemporaryFailure`` is retryable (P-ADR-004's ``Unavailable`` — a timeout or 5xx
that a later attempt may succeed at), and ``PermanentFailure`` is terminal (P-ADR-004's
``Rejected`` — a 4xx or otherwise definitive rejection). A ``Sender`` delivers a payload to a
partner system under a stable idempotency key and the row's trace id (P-ADR-007/X1) and
returns the partner reference it created on success (or ``None`` when there is nothing
to record).
"""

from collections.abc import Mapping
from typing import Any, Protocol


class IntegrationError(Exception):
    """Base error for outbound-integration failures."""


class TemporaryFailure(IntegrationError):
    """A retryable failure (timeout / 5xx): the outbox reschedules the row."""


class PermanentFailure(IntegrationError):
    """A terminal failure (rejected 4xx): the outbox marks the row failed."""


class GrantRevoked(IntegrationError):
    """The OAuth refresh token was rejected as invalid (revoked or expired).

    Neither retryable nor terminal in itself: the dispatcher treats the detecting row
    as an ordinary retryable failure (R-INT-7) but first records that the connection
    is revoked, so the owner is alerted and shown the reconnect banner once.
    """


class Sender(Protocol):
    """Deliver an outbox payload to a partner system.

    ``payload`` is the mapped partner payload, ``idempotency_key`` is the stable key that
    lets the partner de-duplicate repeats, and ``trace_id`` is the row's original trace id
    restored by the dispatcher (P-ADR-007/X1). Raise ``TemporaryFailure`` or
    ``PermanentFailure`` to signal a failure the outbox must retry or abandon.
    """

    def send(
        self,
        *,
        payload: Mapping[str, Any],
        idempotency_key: str,
        trace_id: str,
    ) -> Any:
        """Deliver ``payload``; return the partner reference (or ``None``), else raise."""
        ...
