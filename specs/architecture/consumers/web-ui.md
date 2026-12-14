# Web UI (portal and settings pages)

Status: Active
Requirements: R-CON-1, R-SRC-6, R-NFR-6, R-SEC-2, R-SEC-4, R-SEC-5
Use cases: UC-001, UC-004, UC-005, UC-007
Pattern: P1, P2 (and P-ADR-003 BFF view models)

The React + TypeScript front end (P-ADR-005). It renders two surfaces: the public booking portal
(anonymous customers) and the owner settings pages (login required). It holds no money, time or
status logic — those live in the backend and arrive as BFF view models (P-ADR-003).

## Screens

The screens, their navigation and wireframes are in `specs/architecture/screens.md` (P-ADR-008).
Every view-model example below belongs to a screen state there.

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

## CAPTCHA (CR-2)

P3 runs the invisible CAPTCHA (Cloudflare Turnstile, R-SEC-5) and sends its token with Confirm
as `captchaToken`. The BFF verifies the token before it maps the request with EX-WEB-3; the token
never reaches the booking command or the domain. The story that builds P3 renders the widget and
sends the token; the story that builds the anti-abuse check (UC-001.AC12) verifies it.

## Failure

BFF errors reach the UI in the UI's own terms: validation problems as `fieldErrors` keyed by form
field, domain conflicts (e.g. the slot was just booked) as a retryable message, and unexpected
errors as a generic problem+json with no internals (P-ADR-006). The customer's entered details
are kept when a slot is lost, so they can pick another (UC-001).

Every error view model except field messages carries `reference`, the first 8 characters of the
request's trace id, and the UI shows it with the message (P-ADR-007, CR-2); an unexpected error is
EX-WEB-21.

The slot list (EX-WEB-22, CR-6) gives each day its business-local calendar `day` (`YYYY-MM-DD`),
its display `date` label, the `times` shown and, in the same order, the `slots` they stand for as
UTC `start`/`end` instants: the UI places days in the calendar by `day` — it never parses the
`date` label or guesses the year — and sends the chosen slot's instants on, so nothing is rebuilt
from local display strings (S-009). EX-WEB-1 (the same mapping without `day`) is superseded by
EX-WEB-22 (CR-6).

## Mapping

```yaml
id: EX-WEB-1
mapping: to_slot_list_view
retired: Superseded by EX-WEB-22 (CR-6)
input:
  slots:
    - start_time: "2026-12-01T14:00:00Z"
      end_time: "2026-12-01T14:30:00Z"
  timezone: "America/New_York"
output:
  days:
    - date: "Tuesday 1 December"
      times: ["09:00"]
      slots:
        - start: "2026-12-01T14:00:00Z"
          end: "2026-12-01T14:30:00Z"
```

```yaml
id: EX-WEB-22
mapping: to_slot_list_view
input:
  slots:
    - start_time: "2026-12-01T14:00:00Z"
      end_time: "2026-12-01T14:30:00Z"
  timezone: "America/New_York"
output:
  days:
    - day: "2026-12-01"
      date: "Tuesday 1 December"
      times: ["09:00"]
      slots:
        - start: "2026-12-01T14:00:00Z"
          end: "2026-12-01T14:30:00Z"
```

```yaml
id: EX-WEB-2
mapping: to_booking_confirmation_view
input:
  appointment:
    reference: "APT-0001"
    start_time: "2026-12-01T14:00:00Z"
    reminder_choice: "15_min"
output:
  confirmation:
    reference: "APT-0001"
    dateTime: "Tuesday 1 December, 09:00"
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
  slot: "2026-12-01T14:00:00Z"
output:
  appointment_command:
    customer_name: "A. Customer"
    customer_email: "customer@example.com"
    customer_phone: "01234 567890"
    note: ""
    reminder_choice: "15_min"
    start_time: "2026-12-01T14:00:00Z"
    end_time: "2026-12-01T14:30:00Z"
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
      start_time: "2026-12-04T19:00:00Z"
  timezone: "America/New_York"
output:
  flaggedAppointments:
    - name: "A. Customer"
      phone: "01234 567890"
      email: "customer@example.com"
      dateTime: "Friday 4 December, 14:00"
```

The examples below are added by CR-2: one for each screen state the examples above did not fix.
Inputs use the canonical field names; outputs are the display-ready view models, in camelCase.

```yaml
id: EX-WEB-5
mapping: to_slot_list_view
input:
  slots: []
  timezone: "America/New_York"
  business_phone: "01234 567890"
output:
  days: []
  noSlots:
    message: "There are no free times in the next 30 days."
    businessPhone: "01234 567890"
```

```yaml
id: EX-WEB-6
mapping: to_field_errors_view
input:
  errors:
    - field: customer_name
      code: length
    - field: customer_email
      code: invalid_email
    - field: note
      code: too_long
output:
  fieldErrors:
    name: "Enter a name of 2 to 100 characters."
    email: "Enter a valid email address, like name@example.com."
    note: "Keep the note to 500 characters or fewer."
```

```yaml
id: EX-WEB-7
mapping: to_booking_form_view
input:
  slot:
    start_time: "2026-12-01T14:00:00Z"
    end_time: "2026-12-01T14:30:00Z"
  timezone: "America/New_York"
output:
  slot: "2026-12-01T14:00:00Z"
  slotLabel: "Tuesday 1 December, 09:00"
  noteMaxLength: 500
  reminderOptions:
    - value: "15_min"
      label: "15 minutes before"
      default: true
    - value: "1_hour"
      label: "1 hour before"
      default: false
    - value: "24_hours"
      label: "24 hours before"
      default: false
    - value: "none"
      label: "No reminder"
      default: false
  privacyNoticeUrl: "/privacy"
```

```yaml
id: EX-WEB-8
mapping: to_booking_error_view
input:
  error: slot_taken
  business_phone: "01234 567890"
  trace_id: "4bf92f3577b34da6a3ce929d0e0e4736"
output:
  error:
    reference: "4bf92f35"
    kind: "slotTaken"
    message: "This time was just booked, please pick another."
    returnTo: "slots"
    keepDetails: true
```

```yaml
id: EX-WEB-9
mapping: to_booking_error_view
input:
  error: email_limit_reached
  business_phone: "01234 567890"
  trace_id: "4bf92f3577b34da6a3ce929d0e0e4736"
output:
  error:
    reference: "4bf92f35"
    kind: "limitReached"
    message: "You already have 2 upcoming appointments. Please call 01234 567890 to book another."
    returnTo: null
    keepDetails: true
```

```yaml
id: EX-WEB-10
mapping: to_booking_error_view
input:
  error: rate_limited
  business_phone: "01234 567890"
  trace_id: "4bf92f3577b34da6a3ce929d0e0e4736"
output:
  error:
    reference: "4bf92f35"
    kind: "rateLimited"
    message: "Too many attempts. Please try again later or call 01234 567890."
    returnTo: null
    keepDetails: true
```

```yaml
id: EX-WEB-11
mapping: to_booking_error_view
input:
  error: captcha_failed
  business_phone: "01234 567890"
  trace_id: "4bf92f3577b34da6a3ce929d0e0e4736"
output:
  error:
    reference: "4bf92f35"
    kind: "captchaFailed"
    message: "We couldn't check that you're not a robot. Please try again or call 01234 567890."
    returnTo: null
    keepDetails: true
```

```yaml
id: EX-WEB-12
mapping: to_privacy_notice_view
input:
  settings:
    business_phone: "01234 567890"
    business_address: "1 Main Street, New York, NY 10001"
output:
  contact:
    phone: "01234 567890"
    address: "1 Main Street, New York, NY 10001"
  retentionMonths: 12
```

```yaml
id: EX-WEB-13
mapping: to_login_error_view
input:
  outcome: invalid
output:
  error:
    kind: "invalid"
    message: "The email, password or code is not right."
```

```yaml
id: EX-WEB-14
mapping: to_login_error_view
input:
  outcome: locked
  locked_until: "2026-12-01T19:35:00Z"
  timezone: "America/New_York"
  trace_id: "4bf92f3577b34da6a3ce929d0e0e4736"
output:
  error:
    reference: "4bf92f35"
    kind: "locked"
    message: "Too many failed attempts. Try again after 14:35."
```

```yaml
id: EX-WEB-15
mapping: to_login_error_view
input:
  outcome: session_expired
output:
  error:
    kind: "sessionExpired"
    message: "You were logged out after 8 hours without activity. Please log in again."
```

```yaml
id: EX-WEB-16
mapping: to_settings_view
input:
  settings:
    business_timezone: "America/New_York"
    slot_length_minutes: 30
    business_phone: "01234 567890"
    business_address: "1 Main Street, New York, NY 10001"
    owner_notification_email: "owner@example.com"
  google_connection:
    calendar_id: "primary"
    connection_status: revoked
  flagged_count: 2
output:
  banner:
    kind: "reconnectGoogle"
    message: "Google Calendar is disconnected, so new bookings can't reach it. Reconnect it."
  google:
    status: "Disconnected"
    calendar: "primary"
    action: "Reconnect"
  settings:
    timeZone: "America/New_York"
    timeZoneLocked: true
    slotLengthMinutes: 30
    slotLengthOptions: [15, 30, 45, 60]
    businessPhone: "01234 567890"
    businessAddress: "1 Main Street, New York, NY 10001"
    notificationEmail: "owner@example.com"
  flaggedCount: 2
```

```yaml
id: EX-WEB-17
mapping: to_settings_command
input:
  timeZone: "America/New_York"
  slotLengthMinutes: 45
  businessPhone: "01234 567890"
  businessAddress: "1 Main Street, New York, NY 10001"
  notificationEmail: "owner@example.com"
output:
  settings:
    business_timezone: "America/New_York"
    slot_length_minutes: 45
    business_phone: "01234 567890"
    business_address: "1 Main Street, New York, NY 10001"
    owner_notification_email: "owner@example.com"
```

```yaml
id: EX-WEB-18
mapping: to_privacy_search_view
input:
  email: "Customer@Example.com"
  now: "2026-11-28T09:00:00Z"
  timezone: "America/New_York"
  appointments:
    - reference: "APT-0007"
      start_time: "2026-12-01T14:00:00Z"
      status: Booked
      customer_name: "A. Customer"
      customer_email: "customer@example.com"
      customer_phone: "01234 567890"
      note: ""
    - reference: "APT-0003"
      start_time: "2026-11-04T16:00:00Z"
      status: Cancelled
      customer_name: "A. Customer"
      customer_email: "customer@example.com"
      customer_phone: null
      note: "Back pain"
output:
  email: "customer@example.com"
  count: 2
  appointments:
    - reference: "APT-0007"
      dateTime: "Tuesday 1 December, 09:00"
      status: "Booked"
      upcoming: true
      name: "A. Customer"
      phone: "01234 567890"
      note: ""
    - reference: "APT-0003"
      dateTime: "Wednesday 4 November, 11:00"
      status: "Cancelled"
      upcoming: false
      name: "A. Customer"
      phone: ""
      note: "Back pain"
  canDelete: false
  deleteBlockedReason: "This customer has an upcoming appointment. Cancel it in Google Calendar first, then delete."
```

```yaml
id: EX-WEB-19
mapping: to_privacy_export
input:
  appointments:
    - reference: "APT-0007"
      start_time: "2026-12-01T14:00:00Z"
      status: Booked
      customer_name: "A. Customer"
      customer_email: "customer@example.com"
      customer_phone: "01234 567890"
      note: ""
      reminder_choice: "15_min"
      created_at: "2026-11-27T15:12:00Z"
  timezone: "America/New_York"
output:
  fileName: "customer-data.csv"
  header: [reference, date_time, status, name, email, phone, note, reminder, created]
  rows:
    - ["APT-0007", "2026-12-01 09:00", "Booked", "A. Customer", "customer@example.com", "01234 567890", "", "15 minutes before", "2026-11-27 10:12"]
```

```yaml
id: EX-WEB-20
mapping: to_privacy_delete_result_view
input:
  email: "customer@example.com"
  anonymised_count: 3
  email_log_deleted: 4
output:
  notice: "Deleted the personal details on 3 appointments and 4 sent-email records for customer@example.com."
```

```yaml
id: EX-WEB-21
mapping: to_problem_view
input:
  status: 500
  trace_id: "4bf92f3577b34da6a3ce929d0e0e4736"
  business_phone: "01234 567890"
output:
  error:
    reference: "4bf92f35"
    kind: "unexpected"
    message: "Something went wrong. Please try again, or call 01234 567890 and quote 4bf92f35."
```

## Decisions and assumptions (CR-2)

The first three, and the deletion rule in UC-007, were accepted by Ravi on 2026-12-02.

- **Decided — time zone "set once" (R-RULE-9):** the time zone is a select until the settings
  are first saved, then read-only (EX-WEB-16 `timeZoneLocked`). Changing it later is a support
  task, because stored local-time meanings (the daily update, reminders) would shift.
- **Decided — choosing the calendar (UC-004 step 2):** the Google scopes in R-INT-5
  (`calendar.events`, `calendar.freebusy`) do not allow listing the owner's calendars, so the
  portal can't offer a picker. The portal writes to `primary`, and O2 shows the calendar it uses.
  A picker needs the extra `calendar.calendarlist.readonly` scope: a later requirements change.
- **Decided — clearing flagged appointments:** UC-005.AC5 lists them and the model never
  clears `flagged`, so the list only grows. O2 shows upcoming flagged appointments only; a
  "mark as handled" action is not in scope.
- **Assumption — privacy notice wording:** P5's structure is fixed here; its final wording, and
  the name of the national law (R-SEC-2), come from the business before launch.
- **Decided — visual style (ADR-005):** the customer booking screens (P1–P4) use the look of
  `docs/ui-kit/booking.css` (trimmed, fallback font stacks only, nothing loaded off-site); the
  owner (O1–O3) and privacy (P5) screens reuse its colours in a centred card. The screens keep
  their existing component library where that is already used; the booking surfaces are re-styled
  with the kit's plain classes.
