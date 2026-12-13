# Booking UI kit (reference design)

The agreed look for the customer booking screens. **Reference only:** nothing here is built or run.
The app's signed specs, wording and backend contract win wherever they differ from these files.

- `booking.css`: colours, fonts and layout, as CSS variables on `.bk-page`.
- `Header.tsx`, `Calendar.tsx`, `Steps.tsx`, `Icons.tsx`: header band, month calendar, step
  indicator, time buttons, summary card.
- `BookingPage.tsx`, `types.ts`, `format.ts`: how the kit's author wired them together against a
  stand-in backend. Its values (for example `15m`) and messages are not the app's.

The kit ships with no logo or business name: the header shows the business name as text unless a
logo is configured. The fonts are Fraunces (400, 500) and Inter (400, 500, 600), both open licence.
