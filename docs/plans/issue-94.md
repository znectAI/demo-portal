Status: ready

Use case: none
Criteria: none
Pattern: none
Spec impact: architecture

## Summary
Restyle the customer booking screens (P1–P4) to the look in `docs/ui-kit/booking.css`: P1 becomes
a month calendar with a dot on open days and the chosen day's times beside it, P1–P4 get a header
band (screen title + Time/Details/Confirm steps) over a card layout, and P2/P3 get a summary card.
The owner and privacy screens reuse the same colours in a centred card. Look only — no backend,
API, model, message, dependency or field changes.

## Interfaces
No backend/BFF/data-model change: the screens keep the existing view models (EX-WEB-1/5/6/7/8/9/
10/11/12/13/14/15/16/17/21) and `web/src/lib/booking.ts` unchanged. New web interfaces (tests are
written against these before the screens):

```ts
// web/src/lib/calendar.ts — calendar cells from the slot list, no new field
export interface AvailableDay { dateLabel: string; times: string[]; slots: { start: string; end: string }[] }
// "YYYY-MM-DD": month + day from `dateLabel`; the year is the one of {slots[0].start's UTC year −1,
// 0, +1} that puts the labelled day within one day of the first slot's UTC date, so a local
// 31 December / 1 January resolves to the correct year.
export function dayKey(day: AvailableDay): string
export function dayCounts(days: AvailableDay[]): Map<string, number>   // dayKey -> times.length
export function windowMonths(days: AvailableDay[]): { first: {y:number;m:number}; last: {y:number;m:number} }
```

```tsx
// web/src/components/booking/*
type Step = "time" | "details" | "review";
export function HeaderBand(p: { title: string; step?: Step }): JSX.Element;   // <h1>; steps on P1–P3
export function StepIndicator(p: { step: Step }): JSX.Element;  // <ol aria-label="Booking steps">, aria-current
export function Calendar(p: {
  year: number; month: number; counts: Map<string, number>; selected: string | null;
  canPrev: boolean; canNext: boolean; onPrev: () => void; onNext: () => void; onSelect: (d: string) => void;
}): JSX.Element;   // day buttons aria-label "<day>, <n> times open"|"…, no times"; disabled when 0; dot aria-hidden; hint
export function SummaryCard(p: { slotLabel: string; reminderLabel: string }): JSX.Element;  // "Your appointment" + Reminder row
export function PageShell(p: { title: string; back?: React.ReactNode; children: React.ReactNode }): JSX.Element;  // centred card, one <h1>
```

P1 keeps its states ("Finding free times…", EX-WEB-5, EX-WEB-8) and calls `setSlot(bounds)` then
navigates to `/book/details` on a time. P2/P3 keep EX-WEB-6 field errors and the confirm paths.

## Files to change
- `specs/architecture/decisions/ADR-005-booking-screens-ui-kit.md` — new ADR amending P-ADR-008 §4 (done).
- `specs/architecture/screens.md` — P1–P4 wireframes + accessibility notes (done).
- `specs/architecture/consumers/web-ui.md` — "visual style" line → ADR-005 (done).
- `web/src/styles/booking.css` — new; kit CSS trimmed to used rules, serif/sans mapped to Georgia /
  system sans-serif (no external fonts).
- `web/src/lib/calendar.ts` — new; day-key/date helpers above.
- `web/src/components/booking/{HeaderBand,Calendar,SummaryCard,PageShell}.tsx` — new.
- `web/src/screens/SlotList.tsx` — P1 calendar + time buttons replaces the day list.
- `web/src/screens/BookingDetails.tsx` — P2 header band + steps + summary card, restyled form.
- `web/src/screens/Review.tsx` — P3 header band + steps + summary card.
- `web/src/screens/BookingConfirmation.tsx` — P4 done card.
- `web/src/screens/{PrivacyNotice,OwnerLogin,OwnerSettings,PrivacyRequests}.tsx` — wrapped in `PageShell`.
- `web/src/theme.ts` — MUI `palette.primary` → `#1d63c9`; `web/src/main.tsx` — import `./styles/booking.css`.
- Tests (no step): `web/src/lib/calendar.test.ts`, `web/src/components/booking/{Calendar,HeaderBand,SummaryCard}.test.tsx`
  (new); reworked `web/src/screens/{SlotList,BookingDetails,Review,BookingConfirmation,PrivacyNotice}.test.tsx`
  and `web/src/App.test.tsx`.

## Size
Files: 28
Diff lines: ~1900 added and changed (tests included)

## Steps
```yaml
- id: S1
  title: Spec — ADR-005 and screens.md wireframes
  depends_on: []
  files: [specs/architecture/decisions/ADR-005-booking-screens-ui-kit.md,
          specs/architecture/screens.md, specs/architecture/consumers/web-ui.md]
  done_when: Done in this plan. spec_check still passes; wireframes show calendar, header band,
    summary card and keyboard/dot-not-only accessibility.

- id: S2
  title: Kit CSS and shared booking components
  depends_on: [S1]
  files: [web/src/styles/booking.css, web/src/lib/calendar.ts,
          web/src/components/booking/HeaderBand.tsx, web/src/components/booking/Calendar.tsx,
          web/src/components/booking/SummaryCard.tsx, web/src/components/booking/PageShell.tsx]
  done_when: Unit tests pass (calendar names/dots/prev-next, dayKey/dayCounts, aria-current,
    SummaryCard, PageShell); lint + tsc clean.

- id: S3
  title: P1 calendar and times
  depends_on: [S2]
  files: [web/src/screens/SlotList.tsx]
  done_when: P1 renders band + calendar + chosen day's times (loading/EX-WEB-5/EX-WEB-8 kept);
    picking a day shows times, picking a time calls setSlot + navigates; axe clean.

- id: S4
  title: P2 details form restyle
  depends_on: [S3]
  files: [web/src/screens/BookingDetails.tsx]
  done_when: P2 renders band (Details) + summary card + restyled form; EX-WEB-6 validation/focus
    and navigation unchanged.

- id: S5
  title: P3 review and P4 confirmation restyle
  depends_on: [S4]
  files: [web/src/screens/Review.tsx, web/src/screens/BookingConfirmation.tsx]
  done_when: P3 band (Confirm) + summary card; P4 done card; 201/409/422/5xx and slot-taken/limit/
    captcha paths unchanged.

- id: S6
  title: Owner and privacy screens share the colours
  depends_on: [S2]
  files: [web/src/screens/PrivacyNotice.tsx, web/src/screens/OwnerLogin.tsx,
          web/src/screens/OwnerSettings.tsx, web/src/screens/PrivacyRequests.tsx,
          web/src/theme.ts, web/src/main.tsx]
  done_when: P5/O1/O2/O3 render centred cards with bk colours (one <h1>, contracts unchanged);
    PrivacyNotice + App (NFR-6 axe) tests pass.
```

## Acceptance criteria
1. P1 shows a month calendar, a dot on every open day, and the chosen day's times beside it
   (below at < 640 px); day cells come from the slot list's `date` label + first slot `start`
   (no new field), and `dayKey` picks the year that puts the label within one day of the first
   slot's UTC date. **[UC-001.AC1][NFR-6]**
2. Calendar days and month prev/next are keyboard-operable buttons; the dot is never the only
   sign a day has times (accessible name + hint). **[NFR-6]**
3. P1–P4 show a header band (screen title) in a card layout; P1–P3 show Time/Details/Confirm.
   **[P-ADR-008][ADR-005]**
4. P2 and P3 show a "Your appointment" summary card (slot label + reminder) in place of the line
   above the form. **[UC-001.AC6 (P2)][UC-001.AC2 (P3)]**
5. Colours/spacing/buttons follow the trimmed `booking.css`; fonts are fallback stacks only, no
   off-site load. **[ADR-005][NFR-6]**
6. O1–O3 and P5 use the same colours and are centred in a card. **[ADR-005][UC-007.AC1]**
7. Header band holds only title + steps (no business name/phone/logo); no new dependency; no
   backend/API/model/message changes. **[ADR-005]**
8. Existing states survive: loading, EX-WEB-5, EX-WEB-8 banner, EX-WEB-6 field errors, P3 confirm
   201/409/422/5xx. **[UC-001.AC1][UC-001.AC5][UC-001.AC6]**
9. NFR-6 holds: 360 px+, 44 px targets, WCAG 2.1 AA (axe clean). **[NFR-6]**

## Test plan
1. `SlotList.test.tsx` + `Calendar.test.tsx` (month of days) assert dot/name day buttons and the
   selected day's `times`; `calendar.test.ts` asserts `dayKey`/`dayCounts` use only the label + start,
   including `dayKey` on days either side of 1 January (a 31 December label with a 1 January UTC
   start, and a 1 January label with a 31 December UTC start).
2. `Calendar.test.tsx` drives prev/next and Enter/Space (userEvent) and checks names, disabled
   no-time days and the hint.
3. `HeaderBand.test.tsx` asserts the `<h1>` and step `aria-current` across steps.
4. `BookingDetails.test.tsx` / `Review.test.tsx` assert the summary card shows slotLabel + reminder
   and the old line is gone.
5. Diff review of `booking.css` + `App.test.tsx`/axe assert no off-site fonts are loaded.
6. `PrivacyNotice.test.tsx` (P5) and light owner-screen assertions assert the centred card.
7. Spec review: ADR-005 + screens.md contain no business name/phone/logo and no new dependency.
8. Re-run the reworked SlotList/BookingDetails/Review/BookingConfirmation tests — states/navigation
   unchanged.
9. `App.test.tsx` NFR-6 axe scan passes.

## Risks and assumptions
- The kit's `BookingPage/types/format` are reference-only; specs' wording, reminder values and view
  models win over the kit.
- A grid needs a date per day: derived from `date` label + first slot `start`. The label has no
  year, so `dayKey` chooses the year that keeps the label within one day of the first slot's UTC
  date, which also handles the year boundary.
- The header band keeps existing screen titles and omits the kit's name/phone/logo/intro/chips.
- Owner screens keep MUI controls; only palette + centred-card wrapper change, to stay in the diff
  limit.
- `jest-axe` is configured; new controls must preserve AA or NFR-6 fails.

Status chosen: ready.