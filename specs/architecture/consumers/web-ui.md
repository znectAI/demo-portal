# Web UI (portal and settings pages)

Status: Active
Requirements: R-CON-1, R-SRC-6, R-NFR-6, R-SEC-2, R-SEC-4, R-SEC-5
Use cases: UC-001, UC-004, UC-005, UC-007
Pattern: P1, P2 (and P-ADR-003 BFF view models)

The React + TypeScript front end (P-ADR-005). It renders two surfaces: the public booking portal
(anonymous customers) and the owner settings pages (login required). It holds no money, time or
status logic — those live in the backend and arrive as BFF view models (P-ADR-003).

## Screens

Added by CR-2. Every screen the web UI has, the criteria it serves, and the view-model examples
(below, under Mapping) that fix what it shows. A screen is built by the story that builds its
examples; a story that builds a screen depends on the story that creates the web app.

| Screen | Route | Login | Serves | View models |
|---|---|---|---|---|
| **P1 Pick a time** | `/` | no | UC-001.AC1, UC-001.AC4, UC-001.AC10, UC-001.AC11; UC-001.AC5 (returns here) | EX-WEB-1, EX-WEB-5 |
| **P2 Your details** | `/book/details` | no | UC-001.AC6; UC-007.AC1 (privacy link) | EX-WEB-6, EX-WEB-7 |
| **P3 Check and confirm** | `/book/review` | no | UC-001.AC2, UC-001.AC5, UC-001.AC7, UC-001.AC12 | EX-WEB-3, EX-WEB-8, EX-WEB-9, EX-WEB-10, EX-WEB-11 |
| **P4 Booked** | `/book/done` | no | UC-001.AC2, UC-001.AC13 | EX-WEB-2 |
| **P5 Privacy notice** | `/privacy` | no | UC-007.AC1 | EX-WEB-12 |
| **O1 Owner login** | `/owner/login` | — | UC-004.AC1 | EX-WEB-13, EX-WEB-14, EX-WEB-15 |
| **O2 Settings** | `/owner` | yes | UC-004.AC2, UC-004.AC3, UC-004.AC4; UC-005.AC5 (flagged list) | EX-WEB-4, EX-WEB-6, EX-WEB-16, EX-WEB-17 |
| **O3 Privacy requests** | `/owner/privacy` | yes | UC-007.AC2, UC-007.AC3, UC-007.AC4 | EX-WEB-18, EX-WEB-19, EX-WEB-20 |

When the owner connects or reconnects, Google's own consent screen comes between two visits to
O2 (redirect to Google, back to `/owner/google/callback`, then O2 with a "Connected" notice). The
first owner account is created by a command, not a screen (UC-004.AC5).

### Navigation

```mermaid
flowchart LR
    subgraph Portal["Public portal (no login)"]
        P1[P1 Pick a time] -->|pick a slot| P2[P2 Your details]
        P2 -->|Continue, valid| P3[P3 Check and confirm]
        P2 -->|Change time| P1
        P3 -->|Edit details| P2
        P3 -->|Confirm, saved| P4[P4 Booked]
        P3 -->|slot just taken: details kept| P1
        P2 -.->|Privacy notice link| P5[P5 Privacy notice]
    end
    subgraph Owner["Owner pages (login, 8 h session)"]
        O1[O1 Owner login] -->|password + code| O2[O2 Settings]
        O2 -->|Connect / Reconnect| G([Google consent]) -->|callback| O2
        O2 -->|Privacy requests| O3[O3 Privacy requests]
        O3 -->|Back to settings| O2
        O2 -->|Log out / session expired| O1
        O3 -->|session expired| O1
    end
```

Every portal step keeps what the customer entered while they move between P1, P2 and P3 (in
memory in the browser, never on the server before Confirm). Reloading P2 or P3 without a chosen
slot goes back to P1.

### Wireframes

Drawn at the narrowest supported width (360 px, NFR-6); wider screens centre the same column at
up to 640 px. `[ ]` is a button, `( )` a radio option, `[____]` a field, `>` a link. These fix
content, order and states, not the visual style.

**P1 Pick a time** — the first screen a customer sees.

```text
┌──────────────────────────────────┐
│ Book an appointment              │
│ 30-minute appointment            │
│ Times shown in Amsterdam time    │
├──────────────────────────────────┤
│ Monday 1 December                │
│ [09:00] [09:30] [10:00] [10:30]  │
│ [11:00] [14:00] [14:30]          │
│ Tuesday 2 December               │
│ [09:00] [09:30] [13:00]          │
│ ...           (30 days, by day)  │
│ [ Show more days ]               │
└──────────────────────────────────┘
States
- loading: "Finding free times…"
- no slots (EX-WEB-5):
  "There are no free times in the next
   30 days. Please call 01234 567890."
- returned from P3, slot taken (EX-WEB-8):
  banner "This time was just booked,
  please pick another." above the list
```

**P2 Your details**

```text
┌──────────────────────────────────┐
│ < Change time                    │
│ Monday 1 December, 09:00         │
├──────────────────────────────────┤
│ Name *                           │
│ [______________________________] │
│ Email *                          │
│ [______________________________] │
│ Phone (optional)                 │
│ [______________________________] │
│ Note (optional)          0 / 500 │
│ [______________________________] │
│ [______________________________] │
│ Reminder email                   │
│ (•) 15 minutes before            │
│ ( ) 1 hour before                │
│ ( ) 24 hours before              │
│ ( ) No reminder                  │
│                                  │
│ We use your details only for     │
│ this appointment.                │
│ > Privacy notice                 │
│ [         Continue          ]    │
└──────────────────────────────────┘
States
- field error (EX-WEB-6): the message
  under the field, the field marked
  invalid, focus moved to the first one
```

**P3 Check and confirm**

```text
┌──────────────────────────────────┐
│ Check your appointment           │
├──────────────────────────────────┤
│ When     Monday 1 December, 09:00│
│ Name     A. Customer             │
│ Email    customer@example.com    │
│ Phone    01234 567890            │
│ Note     —                       │
│ Reminder 15 minutes before       │
│ > Edit details                   │
│                                  │
│ (invisible CAPTCHA runs here)    │
│ [          Confirm          ]    │
└──────────────────────────────────┘
States
- confirming: button disabled,
  "Booking…"
- slot just taken (EX-WEB-8): back to P1
  with the banner; details kept
- 2 upcoming already (EX-WEB-9),
  too many attempts (EX-WEB-10),
  CAPTCHA failed (EX-WEB-11): message
  above Confirm, with the phone number
```

**P4 Booked**

```text
┌──────────────────────────────────┐
│ ✓ You're booked                  │
├──────────────────────────────────┤
│ Monday 1 December, 09:00         │
│ Reference APT-0001               │
│                                  │
│ A confirmation email is on its   │
│ way to customer@example.com.     │
│                                  │
│ To cancel or change, please call │
│ 01234 567890                     │
└──────────────────────────────────┘
```

**P5 Privacy notice** — a fixed page; the wording comes from the business (see Assumptions).

```text
┌──────────────────────────────────┐
│ < Back                           │
│ Privacy notice                   │
├──────────────────────────────────┤
│ What we keep: your name, email,  │
│ phone, note and appointment time.│
│ Why: only to deliver your        │
│ appointment. Never marketing.    │
│ How long: 12 months, then your   │
│ details are removed.             │
│ To see or delete your data:      │
│ call 01234 567890 or write to    │
│ 1 Main Street, Amsterdam.        │
└──────────────────────────────────┘
```

**O1 Owner login**

```text
┌──────────────────────────────────┐
│ Owner login                      │
├──────────────────────────────────┤
│ Email                            │
│ [______________________________] │
│ Password                         │
│ [______________________________] │
│ Authenticator code               │
│ [______]                         │
│ [          Log in           ]    │
└──────────────────────────────────┘
States
- wrong email, password or code
  (EX-WEB-13): one message, never which
  part was wrong
- locked (EX-WEB-14): "Too many failed
  attempts. Try again after 14:35."
- session expired (EX-WEB-15): notice
  above the form
```

**O2 Settings** — the owner's home page after login.

```text
┌──────────────────────────────────┐
│ Settings           > Log out     │
├──────────────────────────────────┤
│ ! Google Calendar is disconnected│
│   [ Reconnect Google Calendar ]  │  ← only when revoked/expired
├──────────────────────────────────┤
│ Google Calendar                  │
│ Connected · primary              │
│ [ Reconnect ]                    │
├──────────────────────────────────┤
│ Bookings                         │
│ Time zone  Europe/Amsterdam      │  ← a select until first saved,
│                                  │    then read-only
│ Appointment length               │
│ [ 30 minutes          v ]        │
├──────────────────────────────────┤
│ Business details                 │
│ Phone            [____________]  │
│ Address          [____________]  │
│ Daily update and alerts to       │
│                  [____________]  │
│ [           Save            ]    │
├──────────────────────────────────┤
│ Appointments to check (2)        │
│ Fri 4 Dec 14:00 A. Customer      │
│   01234 567890 · a@example.com   │
│ Fri 4 Dec 15:00 B. Customer      │
│   …                              │
│ Your calendar changed after these│
│ were booked. Call the customer,  │
│ or delete the event to cancel.   │
├──────────────────────────────────┤
│ > Privacy requests               │
└──────────────────────────────────┘
States
- saved: "Settings saved" notice
- field error (EX-WEB-6): under the field
- nothing flagged: the section says
  "Nothing to check."
- not connected yet: "Connect Google
  Calendar" in place of Reconnect
```

**O3 Privacy requests**

```text
┌──────────────────────────────────┐
│ < Settings                       │
│ Privacy requests                 │
├──────────────────────────────────┤
│ Customer email                   │
│ [____________________] [Search]  │
├──────────────────────────────────┤
│ 3 appointments                   │
│ Mon 1 Dec 09:00 · Booked ·       │
│   upcoming                       │
│   A. Customer · 01234 567890     │
│   Note: —                        │
│ Fri 7 Nov 10:00 · Booked         │
│ Tue 4 Nov 11:00 · Cancelled      │
│                                  │
│ [ Download data (CSV) ]          │
│ [ Delete this customer's data ]  │
│ This customer has an upcoming    │
│ appointment. Cancel it in Google │
│ Calendar first, then delete.     │
└──────────────────────────────────┘
States
- no match: "No appointments found for
  that email."
- delete: a confirm step on the page
  ("Delete the details on 3
  appointments? This can't be undone."
  [Delete] [Keep]); then EX-WEB-20
```

### Accessibility (NFR-6, WCAG 2.1 AA)

- Every field has a visible label; required fields say so in the label, not by colour alone.
- Field errors are text under the field, linked with `aria-describedby`; on submit, focus moves to
  the first field with an error. Page-level messages (slot taken, limit, locked) are in a
  `role="alert"` region.
- Slot buttons are real buttons with an accessible name ("Monday 1 December, 09:00"); the time
  list is grouped under a heading per day.
- Touch targets are at least 44 × 44 px; nothing scrolls sideways at 360 px; text contrast is at
  least 4.5:1.
- The invisible CAPTCHA must fall back to an accessible challenge.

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

The examples below are added by CR-2: one for each screen state the examples above did not fix.
Inputs use the canonical field names; outputs are the display-ready view models, in camelCase.

```yaml
id: EX-WEB-5
mapping: to_slot_list_view
input:
  slots: []
  timezone: "Europe/Amsterdam"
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
    start_time: "2026-12-01T08:00:00Z"
    end_time: "2026-12-01T08:30:00Z"
  timezone: "Europe/Amsterdam"
output:
  slot: "2026-12-01T08:00:00Z"
  slotLabel: "Monday 1 December, 09:00"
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
output:
  error:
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
output:
  error:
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
output:
  error:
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
output:
  error:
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
    business_address: "1 Main Street, Amsterdam"
output:
  contact:
    phone: "01234 567890"
    address: "1 Main Street, Amsterdam"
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
  locked_until: "2026-12-01T13:35:00Z"
  timezone: "Europe/Amsterdam"
output:
  error:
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
    business_timezone: "Europe/Amsterdam"
    slot_length_minutes: 30
    business_phone: "01234 567890"
    business_address: "1 Main Street, Amsterdam"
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
    timeZone: "Europe/Amsterdam"
    timeZoneLocked: true
    slotLengthMinutes: 30
    slotLengthOptions: [15, 30, 45, 60]
    businessPhone: "01234 567890"
    businessAddress: "1 Main Street, Amsterdam"
    notificationEmail: "owner@example.com"
  flaggedCount: 2
```

```yaml
id: EX-WEB-17
mapping: to_settings_command
input:
  timeZone: "Europe/Amsterdam"
  slotLengthMinutes: 45
  businessPhone: "01234 567890"
  businessAddress: "1 Main Street, Amsterdam"
  notificationEmail: "owner@example.com"
output:
  settings:
    business_timezone: "Europe/Amsterdam"
    slot_length_minutes: 45
    business_phone: "01234 567890"
    business_address: "1 Main Street, Amsterdam"
    owner_notification_email: "owner@example.com"
```

```yaml
id: EX-WEB-18
mapping: to_privacy_search_view
input:
  email: "Customer@Example.com"
  now: "2026-11-28T09:00:00Z"
  timezone: "Europe/Amsterdam"
  appointments:
    - reference: "APT-0007"
      start_time: "2026-12-01T08:00:00Z"
      status: Booked
      customer_name: "A. Customer"
      customer_email: "customer@example.com"
      customer_phone: "01234 567890"
      note: ""
    - reference: "APT-0003"
      start_time: "2026-11-04T10:00:00Z"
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
      dateTime: "Monday 1 December, 09:00"
      status: "Booked"
      upcoming: true
      name: "A. Customer"
      phone: "01234 567890"
      note: ""
    - reference: "APT-0003"
      dateTime: "Tuesday 4 November, 11:00"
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
      start_time: "2026-12-01T08:00:00Z"
      status: Booked
      customer_name: "A. Customer"
      customer_email: "customer@example.com"
      customer_phone: "01234 567890"
      note: ""
      reminder_choice: "15_min"
      created_at: "2026-11-27T15:12:00Z"
  timezone: "Europe/Amsterdam"
output:
  fileName: "customer-data.csv"
  header: [reference, date_time, status, name, email, phone, note, reminder, created]
  rows:
    - ["APT-0007", "2026-12-01 09:00", "Booked", "A. Customer", "customer@example.com", "01234 567890", "", "15 minutes before", "2026-11-27 16:12"]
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
- **Assumption — visual style:** none is specified; the web-app story picks one accessible
  component library and uses it for every screen.
