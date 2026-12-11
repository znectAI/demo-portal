Status: ready

Use case: UC-001
Criteria: UC-001.AC2, UC-001.AC5
Pattern: P2
Spec impact: none

## Summary

Web side only: build the P3 "Check and confirm" screen (renders the Cloudflare Turnstile widget
and posts the EX-WEB-3 command with `captchaToken`) and the P4 "You're booked" screen from
EX-WEB-2. Handle the slot-taken (EX-WEB-8: banner on a refreshed P1, entered details kept) and
email-limit (EX-WEB-9) outcomes. The backend route `POST /ui/api/bookings`, its mappings and the
P1/P2 screens already exist from S-009/S-010; this story only adds/extends `web/`.

## Interfaces

**Routes** (App.tsx): `/book/review` → `Review`; `/book/done` → `BookingConfirmation`
(replacing the two `ScreenPlaceholder`s).

**`web/src/lib/booking.ts` (extend, exact names)**:
- `export interface ConfirmationView { reference: string; dateTime: string; cancelNote: string }`
  (EX-WEB-2's `confirmation`).
- `export type ConfirmedBooking = { view: ConfirmationView; email: string }`.
- `export function setConfirmation(view: ConfirmationView, email: string): void`
- `export function getConfirmation(): ConfirmedBooking | null`
- `export function clearSlot(): void` — clears only the slot, keeps details.
- `export function setSlotTakenNotice(): void`
- `export function takeSlotTakenNotice(): boolean` — returns the flag and clears it (consume once).
- `clearBooking()` now also clears the slot-taken notice and the stored confirmation.

**`web/src/components/Turnstile.tsx` (new)**:
- `export const TURNSTILE_SITE_KEY = ""` — deploy-configured Cloudflare site key; the widget
  renders nothing when it is empty (local dev/tests), so no remote script loads.
- `export function getCaptchaToken(): string | null` — `window.turnstile?.getResponse?.()` turned
  to `null` when absent/empty.
- `export function resetCaptcha(): void` — `window.turnstile?.reset?.()`, no-op when absent.
- `export function Turnstile(): JSX.Element | null` — injects
  `https://challenges.cloudflare.com/turnstile/v0/api.js` once per page and renders
  `<div className="cf-turnstile" data-sitekey={TURNSTILE_SITE_KEY} … />`.

**`web/src/screens/Review.tsx` (new, P3)** — no props. Redirects `/` (replace) when `getSlot()`
or `getDetails()` is null. Fetches `GET /ui/api/booking-form?start=<slot.start>&end=<slot.end>`
for `slotLabel` and `reminderOptions` (EX-WEB-7). Renders: When (`slotLabel`), Name, Email, Phone
(`—` when empty), Note (`—` when empty), reminder label (option value→label lookup), an "Edit
details" link to `/book/details`, `Turnstile`, and a Confirm button (disabled + "Booking…" while
submitting). Confirm POSTs to `/ui/api/bookings`:
`{ name, email, phone, note, reminder, slot: slot.start, captchaToken: getCaptchaToken() }`.
Outcomes:
- `201 {"confirmation":{reference,dateTime,cancelNote}}` → `clearBooking()`,
  `setConfirmation(view, details.email)`, `navigate("/book/done")`.
- `409 {"error":{"kind":"slotTaken",…}}` (EX-WEB-8) → `clearSlot()`, `setSlotTakenNotice()`,
  `resetCaptcha()`, `navigate("/")` (details kept, list refreshed on P1 mount).
- `422 {"error":{"kind":"limitReached",…}}` (EX-WEB-9) → message + `reference` in a `role="alert"`
  above Confirm; stay on P3. `422 {"fieldErrors":{…}}` shows the same way; `5xx`/network → EX-WEB-21.

**`web/src/screens/BookingConfirmation.tsx` (new, P4)** — no props. Reads `getConfirmation()`
once (state initialiser, safe under StrictMode); `null` → `navigate("/", {replace:true})`.
Renders: "You're booked" heading, `view.dateTime`, `Reference <view.reference>`,
`A confirmation email is on its way to <email>.`, and `view.cancelNote`.

**`web/src/screens/SlotList.tsx` (extend, P1)** — on mount consume `takeSlotTakenNotice()`; when
true render the EX-WEB-8 message "This time was just booked, please pick another." in a
`role="alert"` region above the list. The existing `useEffect` already re-fetches slots each
mount, so the list is refreshed.

**`web/src/screens/BookingDetails.tsx` (extend, P2)** — initialise the name/email/phone/note and
reminder state from `getDetails()` when present, so an AC5 return keeps the entered details.

## Files to change
- `web/src/lib/booking.ts` — confirmation holder, slot-taken notice, `clearSlot`, wider `clearBooking`.
- `web/src/components/Turnstile.tsx` — new: widget, `getCaptchaToken`, `resetCaptcha`, site key.
- `web/src/screens/Review.tsx` — new: P3 review + confirm.
- `web/src/screens/BookingConfirmation.tsx` — new: P4 confirmation.
- `web/src/App.tsx` — route `/book/review` and `/book/done`.
- `web/src/screens/SlotList.tsx` — EX-WEB-8 banner from the notice.
- `web/src/screens/BookingDetails.tsx` — prefill kept details.

Test files (no step): `web/src/lib/booking.test.ts`, `web/src/components/Turnstile.test.tsx`,
`web/src/screens/SlotList.test.tsx`, `web/src/screens/BookingDetails.test.tsx` (extend);
`web/src/screens/Review.test.tsx`, `web/src/screens/BookingConfirmation.test.tsx` (new).

## Size
Files: 13 (7 source + 6 test files) · Diff lines: ~380

## Steps

```yaml
- id: S1
  title: Booking holder, captcha token and Turnstile widget
  depends_on: []
  files: [web/src/lib/booking.ts, web/src/components/Turnstile.tsx]
  done_when: booking.test.ts passes for setConfirmation/getConfirmation/clearSlot/takeSlotTakenNotice
    and the wider clearBooking; Turnstile.test.tsx passes for getCaptchaToken/resetCaptcha (mock
    window.turnstile) and the widget's no-op render without a site key.
- id: S2
  title: P3 review and P4 confirmation screens
  depends_on: [S1]
  files: [web/src/screens/Review.tsx, web/src/screens/BookingConfirmation.tsx, web/src/App.tsx]
  done_when: Review.test.tsx proves the 201→P4 happy path (body includes captchaToken, slot kept as
    the UTC start, POST to /ui/api/bookings), the 409 slot-taken path (clearSlot + notice +
    navigate /), and the 422 limit message; BookingConfirmation.test.tsx proves the P4 render and
    the no-confirmation redirect. App routes resolve both paths.
- id: S3
  title: Slot-taken banner and kept-details prefill
  depends_on: [S1]
  files: [web/src/screens/SlotList.tsx, web/src/screens/BookingDetails.tsx]
  done_when: SlotList.test.tsx proves the EX-WEB-8 banner appears when the notice is set (list still
    re-fetched); BookingDetails.test.tsx proves P2 prefills name/email/phone/note/reminder from
    getDetails() after an AC5 return.
```

## Acceptance criteria
1. **UC-001.AC2** — a valid Confirm posts the EX-WEB-3 command with `captchaToken`, saves as Booked
   (server, S-010), and P4 shows the date, time, reference and the "to cancel or change, please
   call" note with the business phone; the confirmation screen shows the email the message is sent
   to.
2. **UC-001.AC5** — a losing Confirm sees "This time was just booked, please pick another" as a P1
   banner, the slot list refreshes without the taken slot, and the customer's entered details are
   kept (prefilled on return to P2).

## Test plan
- `web/src/screens/Review.test.tsx` `[UC-001.AC2]` — render with slot + details, mock
  `getCaptchaToken` → `"token"`, `bffPost` resolves EX-WEB-2; assert one POST to `/ui/api/bookings`
  whose body is `{name,email,phone,note,reminder:"15_min",slot,captchaToken:"token"}`, and navigation
  to `/book/done` with `clearBooking` + `setConfirmation` called.
- `web/src/screens/BookingConfirmation.test.tsx` `[UC-001.AC2]` — stored confirmation renders
  `dateTime`, `Reference APT-0001`, "on its way to customer@example.com", and the `cancelNote`;
  no stored confirmation redirects to `/`.
- `web/src/screens/Review.test.tsx` `[UC-001.AC5]` — `bffPost` rejects with 409 EX-WEB-8; assert
  `clearSlot()`, `setSlotTakenNotice()`, and navigation to `/`, with details NOT cleared.
- `web/src/screens/SlotList.test.tsx` `[UC-001.AC5]` — notice set → EX-WEB-8 banner rendered and
  slots still fetched (`bffGet` called) so the list omits the taken slot.
- `web/src/screens/BookingDetails.test.tsx` `[UC-001.AC5]` — `getDetails()` returns prior details →
  fields and chosen reminder are prefilled.
- `web/src/screens/Review.test.tsx` `[EX-WEB-9]` — 422 limit body renders the message with phone and
  `reference`, stays on P3, no navigation.

## Risks and assumptions
- CAPTCHA is Cloudflare Turnstile (R-SEC-5, overview assumption). `TURNSTILE_SITE_KEY` defaults
  empty so dev/tests make no remote call; deployment sets it (S-012 adds the verify + real keys).
  Until S-012 the backend ignores `captchaToken`, so booking works without a real key.
- "Details kept" = P2 prefilling from `getDetails()`, on the in-memory holder built in S-009; a
  reload still drops everything (documented P1–P3 behaviour).
- P4's "on its way to <email>" uses the email captured at confirm time (EX-WEB-2 has no email); it
  travels with the confirmation view in the same holder.
- P3 re-fetches `/booking-form` for `slotLabel` so local time stays correct; no client-side TZ math.
- These two criteria are the web half of a two-story delivery; the server halves (Booked, slot
  dropped, one winner) are proven in S-010 (issue-46) and proven end to end here.

Status chosen: ready.