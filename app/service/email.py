"""Email service: apply the delivery/bounce webhook's event to the email log (P4).

The service layer turns an ``EmailDeliveryEvent`` (mapped from the webhook's JSON in the
mapping layer) into an email-log update, disambiguating across the rows that share a
``trace_id`` by preferring the one whose ``recipient`` matches (a booking can enqueue more
than one email under the same trace). A ``BOUNCED`` event hard-fails the matching row via
``mark_bounced`` — reporting ``"duplicate"`` when it is already ``Failed`` — while a
``DELIVERED`` event leaves the row unchanged. No row under the trace id → ``"unknown"``.
"""

from app.canonical.enums import EmailLogStatus
from app.mapping.email_service import EmailDeliveryEvent, EmailDeliveryStatus
from app.repository import email_log


def _prefer_matching(rows, recipient: str | None):
    """Return the row whose ``recipient`` matches, else ``None``.

    An event carrying a ``recipient`` matches only the row for that recipient; if none of
    the rows under the trace id is that recipient's, the event is not this booking's report
    and nothing is applied (never an arbitrary ``rows[0]``). A recipient-less event falls
    back to the single row under the trace id.
    """
    if recipient is None:
        return rows[0]
    for row in rows:
        if row.recipient == recipient:
            return row
    return None


def apply_delivery_event(database_url: str, event: EmailDeliveryEvent) -> str:
    """Apply ``event`` to the email log; return ``"applied"|"duplicate"|"unknown"``.

    ``BOUNCED`` marks the matching row ``Failed`` (a hard bounce, P4) — ``"duplicate"``
    when it is already ``Failed``; ``DELIVERED`` is a no-op. No row under the trace id, or
    no row whose ``recipient`` matches the event's, returns ``"unknown"`` (→ api 404).
    """
    rows = email_log.find_by_trace_id(database_url, event.trace_id)
    if not rows:
        return "unknown"

    row = _prefer_matching(rows, event.recipient)
    if row is None:
        return "unknown"

    if event.status == EmailDeliveryStatus.BOUNCED:
        if row.status == EmailLogStatus.FAILED:
            return "duplicate"
        email_log.mark_bounced(database_url, row.id)
        return "applied"

    # DELIVERED: the row keeps its recorded status (R-INT-12 / P4).
    return "applied"
