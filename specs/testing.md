# Testing and acceptance — Demo portal (Appointment booking)

How the testing and acceptance requirements (R-TEST-1 … R-TEST-7) are met. Every acceptance
criterion (`UC-nnn.ACn`) has at least one test that names it, and every mapping example
(`EX-*-n`) has a test, as required by the constitution and `tools/spec_check`.

## Test levels (R-TEST-2)

- **Unit tests** (pytest) for the slot rules, the reminder rules and the counting rules — the
  pure domain logic (`@pytest.mark.req("UC-001.AC1")` and so on).
- **Integration tests** against the real Postgres engine (never SQLite, constitution 17), with
  Google and the email service simulated at the HTTP boundary, including errors and timeouts.
- **End-to-end tests** in staging against the real Google *test* calendar, one per acceptance
  criterion.

## Environments (R-TEST-1)

- **Local development**, **staging** and **production**.
- Staging runs on the same managed cloud as production, with its own database, a separate Google
  *test* account and calendar, and an email sandbox (or a test sender subdomain that only delivers
  to an allow-list of test addresses). Production secrets are never used in staging.

## Test data (R-TEST-3, R-TEST-4)

- Only made-up customer data in development and staging (for example `test1@<test-domain>`); real
  customer data is never copied out of production.
- Standard test setup: business time zone set, Mon–Fri 09:00–17:00 with a break 12:00–13:00,
  30-minute slots, one blocked date range, and Google test-calendar events marked busy and free.
- Staging has an adjustable test clock so the 2-hour notice, the 30-day horizon, reminder times,
  the 07:00 daily update and daylight-saving changes can be tested without waiting, and a
  one-command reset to the standard setup.

## Who runs acceptance (R-TEST-5, R-TEST-6, R-TEST-7)

- **Ravi (the business owner) owns UAT** and gives the final sign-off (R-TEST-5).
- UAT takes **1 week in staging**: Ravi sets his real working hours, connects a separate test
  Google calendar, and makes at least 10 test bookings from his phone and a computer, covering
  default and chosen reminders, a clash with a busy event, a deletion in Google, a blocked date,
  and the daily update. znectAI provides a checklist mapped to the acceptance criteria (R-TEST-6).
- **Go-live gate**: all acceptance criteria of the first priority group (booking, confirmation
  email, Google Calendar sync, owner settings) pass, no open critical or major defects, and Ravi
  signs off in writing. Reminder and daily-update criteria must pass before those features are
  switched on. After launch Ravi connects his real calendar and makes 1 live test booking that is
  then deleted (R-TEST-7).

## Load and non-functional verification (R-TEST-2, NFR-2, NFR-3)

Before go-live, a load test in staging checks 100 concurrent visitors and the response times in
R-NFR-2 (slot list under 1.5 s, Confirm under 2 s including the free/busy re-check). The load test
is the verification step named in the NFR-2 and NFR-3 rows of the architecture overview.