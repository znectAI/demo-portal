# Google Calendar

Status: Active
Requirements: R-INT-1, R-INT-2, R-INT-3, R-INT-4, R-INT-5, R-INT-6, R-INT-7, R-SRC-4, R-SEC-1, R-SEC-3
Use cases: UC-001, UC-004, UC-005, UC-006
Pattern: P3 (outbound event creation via the outbox), P1 (busy-time reads), P4 (event-status polling)

The owner's existing Google Calendar is the only calendar (R-CON-2). It is the source of the
owner's availability and the destination for every portal booking as an event.

Three flows, all against the Google Calendar API v3:

1. **Create one event per booking** (portal → Google, P3). Runs through the outbox after the
   booking commits, never inside the booking transaction (R-INT-4, R-CON-4).
2. **Read busy times** (Google → portal, read-only, P1). Every 4 minutes (R-INT-2: at least every 5) for the next 30 days to
   filter slots and flag affected appointments, plus a synchronous free/busy re-check at Confirm
   (R-INT-2, R-INT-4).
3. **Poll the status of portal-created events** (Google → portal, read-only). Every 5 minutes to
   detect deletions and moves (R-INT-2, R-RULE-10).

## Flagging affected appointments (UC-005.AC5)

The busy-time read does not only filter slots — it also detects when the owner's own new busy time
overlaps a Booked appointment. Every 4 minutes, after reading the owner's busy intervals, the
portal compares each Booked appointment's `[start_time, end_time]` against them. The interval that
belongs to the appointment's own portal-created event (known by its stored `google_event_id`) is
excluded, so an appointment's own event never flags it. If any *other* busy interval overlaps the
appointment, the owner has blocked time that held it (a break, a day off, reduced hours): the
appointment stays Booked — it is not auto-cancelled and no cancellation email is sent — and its
`flagged` field is set to true (C-4, R-USE-26). The owner then sees the affected appointments on
the settings page (EX-WEB-4) and phones the customers or cancels them himself. Once set, the flag
is not cleared by later calendar changes; the owner resolves it by cancelling the event (so UC-006
marks it Cancelled) or after the appointment has taken place.

This is distinct from UC-006: deleting or moving the appointment's own event makes it Cancelled;
adding a busy event over its time flags it and keeps it Booked.

## Direction and format

Google Calendar API v3 JSON. Event title `Appointment: <customer name>`; start/end from the
appointment; description holds the reference number, email, phone, note and reminder choice; a
private extended property `portalRef` holds the appointment reference; the event id is stored on
the appointment. Busy times read with the `freebusy` query (R-INT-3).

## Transport

HTTPS REST to `googleapis.com`. Event creation uses the outbox with an idempotency key (the
appointment reference) so exactly one event is created even across retries (R-INT-4, R-AC-8).
The free/busy re-check at Confirm is a synchronous call with a 3-second timeout; on timeout the
busy data cached in the last 5 minutes is used (R-INT-4, R-AC-9). Events created directly in
Google Calendar are never imported as bookings — they only block time (R-SCOPE-11).

## Auth

OAuth 2.0. The owner connects once from the settings page and grants the scopes `calendar.events`
and `calendar.freebusy`. The refresh token is stored encrypted (Secret, R-SEC-1); the short-lived
access token lives only in memory. If the token is revoked or expires, the owner gets an alert
email and a "reconnect Google Calendar" banner on the settings page (R-INT-5).

## Access

Access covers one calendar the owner chooses in settings (default his primary). The portal writes
only events it created (identified by `portalRef`) and reads only free/busy from the owner's
other events, never their titles or contents (R-INT-6, R-SEC-1).

## Observability (CR-2)

Each call logs under the current trace id (P-ADR-007): an event creation under its outbox row's
trace, the busy-time poll and deletion detection under their job run's trace. Google takes no
correlation header, so the link is our log line with the request, status and time.

## Failure

Event creation is retried with exponential backoff of 1, 2, 4,
… minutes capped at 30, for up to 24 hours. The owner is alerted by email after 1 hour of
failures and again when the job finally fails; the appointment's sync status is `Pending` until
`Synced`, or `Failed` after 24 hours (R-INT-7, R-AC-8). If the free/busy read fails for more than
15 minutes the owner is alerted, and slots are still offered from portal data and the last cached
busy times (R-INT-7). The owner's reconnect state is visible in `connection_status` and on the
settings page (R-INT-5, UC-004).

## Mapping

```yaml
id: EX-GCAL-1
mapping: to_google_event
input:
  appointment:
    reference: "APT-0001"
    start_time: "2026-12-01T09:00:00Z"
    end_time: "2026-12-01T09:30:00Z"
    customer_name: "A. Customer"
    customer_email: "customer@example.com"
    customer_phone: "01234 567890"
    note: ""
    reminder_choice: "15_min"
output:
  summary: "Appointment: A. Customer"
  start: { dateTime: "2026-12-01T09:00:00Z" }
  end: { dateTime: "2026-12-01T09:30:00Z" }
  description: "Reference: APT-0001\nEmail: customer@example.com\nPhone: 01234 567890\nReminder: 15 minutes before"
  extendedProperties:
    private:
      portalRef: "APT-0001"
```