# Web UI (portal and settings pages)

Status: Active
Requirements: R-CON-1, R-SRC-6, R-NFR-6, R-SEC-4, R-SEC-5
Use cases: UC-001, UC-004, UC-005
Pattern: P1, P2 (and P-ADR-003 BFF view models)

The React + TypeScript front end (P-ADR-005). It renders two surfaces: the public booking portal
(anonymous customers) and the owner settings page (login required). It holds no money, time or
status logic — those live in the backend and arrive as BFF view models (P-ADR-003).

## Direction and format

Reads and commands over the backend-for-frontend, by convention `GET`/`POST /ui/api`. View models
are display-ready JSON in camelCase: local time strings in the business time zone, human-readable
labels, and `fieldErrors` keyed by the form's field names.

## Transport

HTTPS (TLS 1.2+, HSTS) to the backend BFF; the browser never talks to Google or the email service
directly.

## Auth

- The public portal is anonymous — no account (R-SCOPE-5).
- The settings pages require the owner login: email + password (12+ characters) + a TOTP one-time
  code; 5 failed attempts lock the account for 15 minutes; the session expires after 8 hours of
  inactivity (R-SEC-4).

## Access

Customers see only free/busy slots, never other customers' details (R-ROLE-1). The owner sees all
appointment and customer data (R-ROLE-2). Free/busy is public; customer data is Confidential
(R-SEC-1).

## Flagged appointments view

The owner's settings page also shows the appointments a Google Calendar change affected
(UC-005.AC5, C-4): each appointment that stays Booked with `flagged = true`, listed with the
customer's name, phone, email and the appointment's date and time, so the owner knows which booking
to phone about or cancel himself. This is read-only — the portal does not cancel or reschedule in
the UI (R-SCOPE-6); the owner phones the customer or deletes the event in Google Calendar (which
UC-006 turns into a Cancellation). The list arrives as a BFF view model (P-ADR-003); customer data
is Confidential and shown only to the owner (R-SEC-1, R-ROLE-2).

## Failure

BFF errors reach the UI in the UI's own terms: validation problems as `fieldErrors` keyed by form
field, domain conflicts (e.g. the slot was just booked) as a retryable message, and unexpected
errors as a generic problem+json with no internals (P-ADR-006). The customer's entered details
are kept when a slot is lost, so they can pick another (UC-001).

## Mapping

```yaml
id: EX-WEB-1
mapping: to_slot_list_view
input:
  slots:
    - start_time: "2026-12-01T09:00:00Z"
      end_time: "2026-12-01T09:30:00Z"
  timezone: "Europe/Amsterdam"
output:
  days:
    - date: "Monday 1 December"
      times: ["09:00", "09:30"]
```

```yaml
id: EX-WEB-2
mapping: to_booking_confirmation_view
input:
  appointment:
    reference: "APT-0001"
    start_time: "2026-12-01T09:00:00Z"
    reminder_choice: "15_min"
output:
  confirmation:
    reference: "APT-0001"
    dateTime: "Monday 1 December, 09:00"
    cancelNote: "To cancel or change, please call 01234 567890"
```

```yaml
id: EX-WEB-3
mapping: to_booking_command
input:
  name: "A. Customer"
  email: "customer@example.com"
  phone: "01234 567890"
  note: ""
  reminder: "15_min"
  slot: "2026-12-01T09:00:00Z"
output:
  appointment_command:
    customer_name: "A. Customer"
    customer_email: "customer@example.com"
    customer_phone: "01234 567890"
    note: ""
    reminder_choice: "15_min"
    start_time: "2026-12-01T09:00:00Z"
    end_time: "2026-12-01T09:30:00Z"
```

```yaml
id: EX-WEB-4
mapping: to_flagged_appointments_view
input:
  appointments:
    - reference: "APT-0001"
      customer_name: "A. Customer"
      customer_phone: "01234 567890"
      customer_email: "customer@example.com"
      start_time: "2026-12-04T14:00:00Z"
  timezone: "Europe/Amsterdam"
output:
  flaggedAppointments:
    - name: "A. Customer"
      phone: "01234 567890"
      email: "customer@example.com"
      dateTime: "Friday 4 December, 14:00"
```