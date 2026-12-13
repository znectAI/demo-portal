"""Google Calendar sync handler (S-011, S5): turn outbox dispatch events back into
appointment state.

The outbox dispatcher (P-ADR-004 / P7) notifies this per-channel handler after each
attempt resolves. ``on_sent`` records the created/existing Google event id and sets
``google_sync_status=Synced`` (UC-001.AC3); ``on_retry`` leaves the appointment
``Pending`` and, once the row has been failing for over an hour, enqueues the owner's
"hour" alert exactly once; ``on_failed`` sets ``Failed`` and enqueues the "final" alert
(UC-001.AC8). Exactly one Google event is created across retries because every attempt
carries the appointment reference as its idempotency key — the sender lists-then-creates
on the reference (R-AC-8).

The alert emails are themselves outbox rows on the ``email`` channel, keyed
``alert:google-sync:{stage}:{reference}`` so ``has_idempotency_key`` makes each stage
fire at most once. The service talks to the repository/mapping layers only — it never
imports SQLAlchemy/httpx (P-ADR-006 rule 4) nor the jobs layer (it is duck-typed by the
dispatcher's ``SyncHandler`` protocol).
"""

from dataclasses import asdict
from datetime import UTC, datetime, timedelta

from app.mapping.email_service import GoogleSyncAlertStage, to_google_sync_alert_email
from app.repository import appointments, db
from app.repository import outbox as outbox_repo
from app.repository import settings as settings_repo
from app.service.google_connection import mark_revoked

# The alert email rides the normal email outbox channel (S-005), sent on the next drain.
_EMAIL_CHANNEL = "email"
# UC-001.AC8: each alert stage fires once per appointment (guarded by has_idempotency_key).
_ALERT_KEY = "alert:google-sync:{stage}:{reference}"
# S-011: an alert email is retried a handful of times before its row is abandoned.
_ALERT_RETRY = outbox_repo.RetryPolicy(max_attempts=4)
# UC-001.AC8: the "hour" alert fires once failures have persisted for over an hour.
_ALERT_AFTER = timedelta(hours=1)


class CalendarSyncHandler:
    """Apply Google event outbox outcomes to the appointment's sync status."""

    def __init__(self, database_url: str) -> None:
        self._database_url = database_url

    def on_sent(self, row: outbox_repo.OutboxRow, result: object) -> None:
        """Record the created/existing event id and mark the appointment ``Synced``."""
        with db.transaction(self._database_url) as conn:
            appointments.mark_google_synced(
                conn, reference=row.idempotency_key, event_id=str(result)
            )

    def on_retry(self, row: outbox_repo.OutboxRow, now: datetime) -> None:
        """Keep ``Pending``; after an hour of failures, enqueue the "hour" alert once."""
        if now - row.created_at < _ALERT_AFTER:
            return
        self._enqueue_alert(
            reference=row.idempotency_key,
            stage="hour",
            trace_id=row.trace_id,
            now=now,
        )

    def on_failed(self, row: outbox_repo.OutboxRow) -> None:
        """Mark the appointment ``Failed`` and enqueue the "final" alert."""
        with db.transaction(self._database_url) as conn:
            appointments.mark_google_failed(conn, reference=row.idempotency_key)
        self._enqueue_alert(
            reference=row.idempotency_key,
            stage="final",
            trace_id=row.trace_id,
            now=datetime.now(UTC),
        )

    def on_revoked(self, row: outbox_repo.OutboxRow, now: datetime) -> None:
        """Mark the connection revoked and enqueue the owner's one reconnect alert.

        S-025: the detecting row is then retried normally by the dispatcher; this hook
        only latches the revocation (once per episode) and alerts the owner. It is
        idempotent across the row's retries — the repository transition guard makes a
        second call a no-op.
        """
        mark_revoked(self._database_url, now=now, trace_id=row.trace_id)

    def _enqueue_alert(
        self,
        *,
        reference: str,
        stage: GoogleSyncAlertStage,
        trace_id: str,
        now: datetime,
    ) -> int | None:
        """Enqueue the owner's Google sync alert; ``None`` when it is already enqueued.

        The alert is an ``email``-channel outbox row keyed
        ``alert:google-sync:{stage}:{reference}`` with the mapping's ``AlertEmail`` as
        its ``email`` body, so the transactional email sender can deliver it on a later
        drain (S-006). ``has_idempotency_key`` makes each stage fire exactly once across
        retries (UC-001.AC8). Returns the new row id, or ``None`` when that key already
        exists (or the owner has no notification email to address).
        """
        with db.transaction(self._database_url) as conn:
            settings = settings_repo.load_settings(conn)
        owner_email = settings.owner_notification_email if settings is not None else ""
        if not owner_email:
            return None

        key = _ALERT_KEY.format(stage=stage, reference=reference)
        if outbox_repo.has_idempotency_key(self._database_url, key):
            return None

        with db.transaction(self._database_url) as conn:
            return outbox_repo.insert(
                conn,
                channel=_EMAIL_CHANNEL,
                idempotency_key=key,
                payload={
                    "type": "alert",
                    "appointment_reference": reference,
                    "recipient": owner_email,
                    "scheduled_time": now.astimezone(UTC).isoformat(),
                    "email": asdict(
                        to_google_sync_alert_email(
                            owner_email=owner_email,
                            stage=stage,
                            reference=reference,
                            trace_id=trace_id,
                        )
                    ),
                },
                retry=_ALERT_RETRY,
                now=now,
            )
