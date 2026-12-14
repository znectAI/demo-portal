# Screens — Demo portal (Appointment booking)

Added by CR-2 (P-ADR-008). Use cases: UC-001, UC-004, UC-005, UC-007.

## Screens

Every screen the web UI has (P-ADR-008), the criteria it serves, and the view-model examples in
`consumers/web-ui.md` that fix what it shows. A screen is built by the story that builds its
examples; a story that builds a screen depends on the story that creates the web app.

| Screen | Route | Login | Serves | View models |
|---|---|---|---|---|
| **P1 Pick a time** | `/` | no | UC-001.AC1, UC-001.AC4, UC-001.AC10, UC-001.AC11; UC-001.AC5 (returns here) | EX-WEB-22, EX-WEB-5, EX-WEB-21 |
| **P2 Your details** | `/book/details` | no | UC-001.AC6; UC-007.AC1 (privacy link) | EX-WEB-6, EX-WEB-7 |
| **P3 Check and confirm** | `/book/review` | no | UC-001.AC2, UC-001.AC5, UC-001.AC7, UC-001.AC12 | EX-WEB-3, EX-WEB-8, EX-WEB-9, EX-WEB-10, EX-WEB-11, EX-WEB-21 |
| **P4 Booked** | `/book/done` | no | UC-001.AC2, UC-001.AC13 | EX-WEB-2 |
| **P5 Privacy notice** | `/privacy` | no | UC-007.AC1 | EX-WEB-12 |
| **O1 Owner login** | `/owner/login` | — | UC-004.AC1 | EX-WEB-13, EX-WEB-14, EX-WEB-15 |
| **O2 Settings** | `/owner` | yes | UC-004.AC2, UC-004.AC3, UC-004.AC4; UC-005.AC5 (flagged list) | EX-WEB-4, EX-WEB-6, EX-WEB-16, EX-WEB-17, EX-WEB-21 |
| **O3 Privacy requests** | `/owner/privacy` | yes | UC-007.AC2, UC-007.AC3, UC-007.AC4 | EX-WEB-18, EX-WEB-19, EX-WEB-20, EX-WEB-21 |

When the owner connects or reconnects, Google's own consent screen comes between two visits to
O2 (redirect to Google, back to `/owner/google/callback`, then O2 with a "Connected" notice). The
first owner account is created by a command, not a screen (UC-004.AC5).

## Navigation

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

## Wireframes

Drawn at the narrowest supported width (360 px, NFR-6); wider screens centre the same column at
up to 640 px. `[ ]` is a button, `( )` a radio option, `[____]` a field, `>` a link. These fix
content, order and states, not the visual style. Visual style is decided by ADR-005: the customer
booking screens (P1–P4) use the look of `docs/ui-kit/booking.css` (trimmed to the rules used,
fallback font stacks only, nothing loaded off-site), and the owner and privacy screens reuse its
colours in a centred card. On every screen that calls the backend, an unexpected error shows
EX-WEB-21's message with its reference (P-ADR-007); error messages other than field messages end
with that reference.

**P1 Pick a time** — the first screen a customer sees.

```text
┌─────────────────────────────────────┐
│ ▒ Header band (dark, rounded) ▒     │
│ Book an appointment                 │
│ ① Time — ② Details — ③ Confirm      │
├─────────────────────────────────────┤
│ ┌ Card ──────────────────────────┐  │
│ │ ‹  December 2026            ›  │  │
│ │ Mo Tu We Th Fr Sa Su           │  │
│ │        1  2  3  4  5  6        │  │
│ │  7  8  9 10 11 12 13           │  │
│ │  …   (days with open times     │  │
│ │       show a dot)              │  │
│ │                                │  │
│ │  Tuesday 1 December            │  │
│ │  [09:00] [09:30] [10:00]       │  │
│ │  [10:30] [11:00] [14:00]       │  │
│ │  [14:30]                       │  │
│ │  (times sit beside the         │  │
│ │  calendar; below it on a       │  │
│ │  phone)                        │  │
│ │  Days with a dot have open     │  │
│ │  times.                        │  │
│ │                   [ Continue ] │  │
│ └────────────────────────────────┘  │
└─────────────────────────────────────┘
States
- loading: "Finding free times…"
- no slots (EX-WEB-5):
  "There are no free times in the next
   30 days. Please call 01234 567890."
- returned from P3, slot taken (EX-WEB-8):
  banner "This time was just booked,
  please pick another." above the card
- each day button's accessible name is
  "<day>, <n> times open" or "<day>, no
  times"; days without open times are
  disabled. The dot is never the only
  sign: the name says it and the hint
  "Days with a dot have open times."
- the calendar is keyboard-usable: the
  month prev/next and every day are
  buttons, Enter/Space picks a day, and
  a day's times appear next to/below the
  calendar; Continue stays disabled until
  a time is chosen.
```

**P2 Your details**

```text
┌─────────────────────────────────────┐
│ ▒ Header band ▒                     │
│ Your details                        │
│ ① Time — ② Details — ③ Confirm      │
├─────────────────────────────────────┤
│ ┌ Card ────────────────────────┐    │
│ │ < Change time                │    │
│ │ Name *                       │    │
│ │ [__________________________] │    │
│ │ Email *                      │    │
│ │ [__________________________] │    │
│ │ Phone (optional)             │    │
│ │ [__________________________] │    │
│ │ Note (optional)     0 / 500  │    │
│ │ [__________________________] │    │
│ │ Reminder email               │    │
│ │ (•) 15 minutes before        │    │
│ │ ( ) 1 hour before            │    │
│ │ ( ) 24 hours before          │    │
│ │ ( ) No reminder              │    │
│ │ We use your details only for │    │
│ │ this appointment.            │    │
│ │ > Privacy notice             │    │
│ │ [ Back ]      [ Continue ]   │    │
│ └───────────────────────────────┘    │
│ ┌ Your appointment (summary card) ┐  │
│ │ Tuesday 1 December, 09:00       │  │
│ │ Reminder: 15 minutes before     │  │
│ └─────────────────────────────────┘  │
└─────────────────────────────────────┘
States
- field error (EX-WEB-6): the message
  under the field, the field marked
  invalid, focus moved to the first one
```

The line with the chosen time is a **summary card** ("Your appointment") that shows the slot
label (EX-WEB-7 `slotLabel`) and the chosen reminder; it sits beside the form on wide screens and
stacks on a phone.

**P3 Check and confirm**

```text
┌─────────────────────────────────────┐
│ ▒ Header band ▒                     │
│ Check and confirm                   │
│ ① Time — ② Details — ③ Confirm      │
├─────────────────────────────────────┤
│ ┌ Card ────────────────────────┐    │
│ │ When    Tuesday 1 December,  │    │
│ │         09:00                │    │
│ │ Name    A. Customer          │    │
│ │ Email   customer@example.com │    │
│ │ Phone   01234 567890         │    │
│ │ Note    —                    │    │
│ │ Reminder 15 minutes before   │    │
│ │ > Edit details               │    │
│ │ (invisible CAPTCHA runs here)│    │
│ │ [ Edit details ] [ Confirm ] │    │
│ └───────────────────────────────┘    │
│ ┌ Your appointment (summary card) ┐  │
│ │ Tuesday 1 December, 09:00       │  │
│ │ Reminder: 15 minutes before     │  │
│ └─────────────────────────────────┘  │
└─────────────────────────────────────┘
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
┌─────────────────────────────────────┐
│ ▒ Header band ▒                     │
│ ✓ You're booked                     │
├─────────────────────────────────────┤
│ ┌ Card ────────────────────────┐    │
│ │ Tuesday 1 December, 09:00     │    │
│ │ Reference APT-0001            │    │
│ │                               │    │
│ │ A confirmation email is on    │    │
│ │ its way to customer@example.  │    │
│ │ com.                          │    │
│ │                               │    │
│ │ To cancel or change, please   │    │
│ │ call 01234 567890             │    │
│ └───────────────────────────────┘    │
└─────────────────────────────────────┘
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
│ 1 Main Street, New York, NY.     │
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
│ Time zone  America/New_York      │  ← a select until first saved,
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

## Accessibility (NFR-6, WCAG 2.1 AA)

- Every field has a visible label; required fields say so in the label, not by colour alone.
- Field errors are text under the field, linked with `aria-describedby`; on submit, focus moves to
  the first field with an error. Page-level messages (slot taken, limit, locked) are in a
  `role="alert"` region.
- Calendar days and time buttons are real `<button>`s with accessible names: a day is
  "<day>, <n> times open" (or "<day>, no times"), a time is "<day>, HH:MM". Days with no open
  times are disabled. The dot is never the only sign that a day has times: the button's name
  states it, and the hint under the calendar ("Days with a dot have open times.") repeats it.
- The calendar works by keyboard: the month prev/next and every day are buttons; Tab or the arrow
  keys reach them and Enter or Space picks a day, whose times then appear next to or below the
  calendar.
- Touch targets are at least 44 × 44 px; nothing scrolls sideways at 360 px; text contrast is at
  least 4.5:1.
- The invisible CAPTCHA must fall back to an accessible challenge.
