"""Google-connection revocation service (S-025, S2).

``mark_revoked`` is the revocation latch: in one transaction it flips a ``connected``
``google_connection`` row to ``revoked`` (via the repository's
``set_status_if_connected`` once-per-episode guard) and, on that transition, enqueues
exactly one owner alert email on the ``email`` outbox channel. The alert is keyed
``alert:google-connection:{trace_id}``, mirroring the Google sync alerts' shape so the
transactional email sender (S-005/S-006) delivers it on a later drain. When the owner has
no notification email the status still flips (the latch is the status transition, not the
email); a second call — or a row already ``revoked``/``expired``/never connected — is a
no-op.

``re_enqueue_pending_google_events`` is the reconnect companion: after the S-014 connect
flow re-establishes the grant it resets every still-``pending`` ``google_calendar`` outbox
row to due-now so the S-011 sync handler creates its event on the next drain.

The service talks to the repository/mapping layers only — it never imports
SQLAlchemy/httpx (P-ADR-006 rule 4).
"""

from dataclasses import asdict
from datetime import UTC, datetime

from app.canonical.enums import GoogleConnectionStatus
from app.mapping.email_service import to_google_reconnect_alert_email
from app.repository import db
from app.repository import google_connection as google_connection_repo
from app.repository import outbox as outbox_repo
from app.repository import settings as settings_repo

# The alert email rides the normal email outbox channel (S-005), sent on the next drain.
_EMAIL_CHANNEL = "email"
# UC-004.AC2: one reconnect alert per revocation episode, guarded by the status transition.
_ALERT_KEY = "alert:google-connection:{trace_id}"
# S-025: the reconnect alert is retried a handful of times before its row is abandoned.
_ALERT_RETRY = outbox_repo.RetryPolicy(max_attempts=4)


def mark_revoked(database_url: str, *, now: datetime, trace_id: str) -> bool:
    """Flip a connected connection to ``revoked`` and enqueue exactly one alert.

    In one transaction the once-per-episode ``set_status_if_connected`` guard runs first;
    only a real ``connected -> revoked`` transition proceeds, so a second call (or an
    already-``revoked``/``expired``/never-connected row) is a no-op that enqueues nothing.
    On a transition the owner's one reconnect alert is enqueued — unless there is no
    notification email, in which case the status is still marked revoked and no row is
    written. Returns ``True`` iff the transition happened.
    """
    with db.transaction(database_url) as conn:
        changed = google_connection_repo.set_status_if_connected(
            conn, status=GoogleConnectionStatus.REVOKED
        )
        if not changed:
            return False

        settings = settings_repo.load_settings(conn)
        owner_email = settings.owner_notification_email if settings is not None else ""
        if owner_email:
            outbox_repo.insert(
                conn,
                channel=_EMAIL_CHANNEL,
                idempotency_key=_ALERT_KEY.format(trace_id=trace_id),
                payload={
                    "type": "alert",
                    "recipient": owner_email,
                    "scheduled_time": now.astimezone(UTC).isoformat(),
                    "email": asdict(
                        to_google_reconnect_alert_email(
                            owner_email=owner_email,
                            trace_id=trace_id,
                        )
                    ),
                },
                retry=_ALERT_RETRY,
                now=now,
            )
        return True


def re_enqueue_pending_google_events(database_url: str, now: datetime) -> int:
    """Reset the still-``pending`` ``google_calendar`` rows to due-now; return the count.

    Called after the owner reconnects (S-014/S-025) so the S-011 sync handler creates
    their events on the next drain instead of waiting out a stale backoff.
    """
    return outbox_repo.re_enqueue_pending(database_url, channel="google_calendar", now=now)
