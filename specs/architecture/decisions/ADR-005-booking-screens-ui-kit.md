# ADR-005 Booking screens styled with the UI-kit look

Status: Accepted
Requirements: R-NFR-6
Use cases: UC-001, UC-004, UC-007
Amends: P-ADR-008 (clause 4, in part)

## Context

P-ADR-008 clause 4 leaves visual style to "one accessible component library". The customer
booking screens (P1–P4) were built unstyled around that clause and are hard to use. A design
reference (`docs/ui-kit/`) now fixes the agreed look with plain CSS classes (`booking.css`) rather
than a component library, and issue #94 restyles the screens to it. This departure from the
"component library" clause is a project decision, so it is recorded here.

## Decision

- The four customer booking screens adopt the layout and colour/spacing/button system of
  `docs/ui-kit/booking.css`, **trimmed to the rules the screens use**.
- Layout follows the kit: P1 is a month calendar with a dot on days that have open times and the
  chosen day's times beside it (below on a phone), replacing the day-by-day list; P1–P4 share a
  header band (screen title, plus a Time/Details/Confirm step indicator on P1–P3) over a card
  layout; P2 and P3 show a summary card for the chosen appointment instead of the line above the
  form.
- The owner screens (O1–O3) and the privacy notice (P5) reuse the same colours and are centred in
  a card. They keep their existing MUI controls, re-themed to the kit palette.
- **No web fonts** and nothing loaded from another site: `--bk-serif` falls back to Georgia and
  `--bk-sans` to the system sans-serif stack.
- **No new dependencies**, and no backend, API, data-model or message changes.
- The header band holds only the screen title and step indicator — **no business name, phone or
  logo**.
- The calendar's day cells are derived from the slot list the API already returns (each day's
  `date` label and its first slot's `start`); no new field is requested. A day key is the label's
  month and day combined with the year (of the first slot's UTC date, plus or minus one) that puts
  the labelled day within one day of that slot's UTC date, so days either side of 1 January land on
  the correct year.

## Consequences

- `specs/architecture/screens.md` wireframes are updated in the same change (calendar, header
  band, summary card, accessibility).
- `specs/architecture/consumers/web-ui.md` no longer says visual style is unspecified.
- NFR-6 still holds: 360 px and up, 44 px touch targets, WCAG 2.1 AA, keyboard use of the
  calendar, and the dot is never the only sign that a day has times.
- The tests and web code change together with this spec.