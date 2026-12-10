Status: ready

Use case: UC-007
Criteria: UC-007.AC1
Pattern: P1
Spec impact: none

## Summary
Build the public P5 privacy-notice page and its anonymous BFF endpoint. The page renders
EX-WEB-12's view model — the business phone/address from the S-003 settings row plus the fixed
12-month retention — with the placeholder wording from `screens.md`/EX-WEB-12 (data used only to
deliver the appointment, never for marketing, anonymised after 12 months, how to ask for
access/deletion). The P2 "Privacy notice" link already exists from S-009 (EX-WEB-7); only the
`/privacy` `ScreenPlaceholder` is replaced.

## Interfaces

Backend mapping (`app/mapping/web_ui.py`, extend — pure, no FastAPI/DB/httpx imports):

- `to_privacy_notice_view(*, business_phone: str, business_address: str) -> dict` (EX-WEB-12).
  Returns exactly:
  ```json
  {"contact": {"phone": "<business_phone>", "address": "<business_address>"}, "retentionMonths": 12}
  ```
  `retentionMonths` is the constant `12` (persistence.yaml: appointments anonymised 12 months
  after the appointment date, R-SRC-1).

Backend endpoint (new router `app/api/privacy.py`, its own module to avoid the parallel S-010
edits to `web_bff.py`):

- `GET /ui/api/privacy` — **anonymous** (no `require_role`), reads the seeded settings row via
  `slot_list.get_settings(settings.database_url)` and returns `200` with
  `to_privacy_notice_view(business_phone=..., business_address=...)`. A missing settings row
  blows up as the existing `500` problem+json (`{"traceId": ...}`), matching `/slots` and
  `/booking-form`. Router factory: `create_privacy_router(settings: Settings) -> APIRouter`,
  registered in `app/main.py` with the existing `/ui/api` prefix.

Web screen (`web/src/screens/PrivacyNotice.tsx`, new):

- `interface PrivacyNoticeView { contact: { phone: string; address: string }; retentionMonths: number }`.
- Fetches `bffGet<PrivacyNoticeView>("/privacy")`; states `loading` / `error` (EX-WEB-21 via
  `ErrorView`, message "Something went wrong. Please try again.") / `ready`.
- Renders an `<h1>` "Privacy notice" in **every** state (keeps `App.test.tsx`'s screens.md
  one-`<h1>` contract green). In `ready`, renders the placeholder wording with the view's values:
  - "We use your details only to deliver your appointment, and never for marketing."
  - "Appointments are anonymised after {retentionMonths} months."
  - "To see or delete your data, call {phone} or write to {address}."
  (The exact prose is a placeholder — see Risks.) A "‹ Back" control calls `useNavigate()(-1)`.

`web/src/App.tsx` (one-line): route `/privacy` to `<PrivacyNotice />` instead of the placeholder.

## Files to change
- `app/mapping/web_ui.py` — add `to_privacy_notice_view` (EX-WEB-12).
- `app/api/privacy.py` — new `create_privacy_router` with anonymous `GET /privacy`.
- `app/main.py` — import and `include_router(create_privacy_router(resolved), prefix="/ui/api")`.
- `web/src/screens/PrivacyNotice.tsx` — the P5 screen (new).
- `web/src/App.tsx` — route `/privacy` to `PrivacyNotice`.

Test files (no step): `tests/test_web_ui_mapping.py` (extend), `tests/test_privacy_api.py` (new),
`web/src/screens/PrivacyNotice.test.tsx` (new).

## Size
Files: 8 (5 source + 3 test)
Diff lines: ~250 (screen + its React test are the bulk).

## Steps
```yaml
- id: S1
  title: Privacy-notice view mapping (EX-WEB-12)
  depends_on: []
  files: [app/mapping/web_ui.py]
  done_when: to_privacy_notice_view returns the exact EX-WEB-12 body for a pinned phone/address;
    a dedicated test cites EX-WEB-12 so the generic consumer-example runner skips it.
- id: S2
  title: Anonymous privacy BFF endpoint
  depends_on: [S1]
  files: [app/api/privacy.py, app/main.py]
  done_when: GET /ui/api/privacy returns 200 with the EX-WEB-12 body for a seeded settings row
    (no auth token needed), and the existing 500 problem+json when the row is missing.
- id: S3
  title: P5 screen and route
  depends_on: [S2]
  files: [web/src/screens/PrivacyNotice.tsx, web/src/App.tsx]
  done_when: /privacy renders the h1 + the three AC1 facts (deliver-only/never marketing,
    anonymised after 12 months, phone + address) from the view, the EX-WEB-21 error state on
    failure, and App.test.tsx's screens.md route test still passes.
```

## Acceptance criteria
1. **UC-007.AC1** — the P2 booking form shows a "Privacy notice" link (already shipped in S-009,
   EX-WEB-7 `privacyNoticeUrl: "/privacy"`), and it opens `/privacy` without login; the page says
   the data is used only to deliver the appointment and never for marketing, that appointments
   are anonymised after 12 months, and how to ask the business (its phone and address from S-003)
   for access or deletion.

## Test plan
- UC-007.AC1 (backend) — `tests/test_privacy_api.py` with `@pytest.mark.req("UC-007.AC1")`:
  seed the settings row, `GET /ui/api/privacy` is `200` with no auth/CSRF headers and the body is
  `{"contact": {"phone": _PHONE, "address": _ADDRESS}, "retentionMonths": 12}`; a cleared settings
  row returns `500` problem+json `{"traceId": ...}`.
- UC-007.AC1 (web) — `web/src/screens/PrivacyNotice.test.tsx` with `[UC-007.AC1]` in the titles:
  mock `bffGet` to return the view and assert the heading, "never for marketing" /
  "anonymised after 12 months" text, and the phone + address; a rejected `bffGet` renders
  `ErrorView` (EX-WEB-21).
- EX-WEB-12 — `tests/test_web_ui_mapping.py::test_ex_web_12_privacy_notice_view`
  (`@pytest.mark.req("EX-WEB-12")`), pins the mapping byte-for-byte for a known phone/address.

## Risks and assumptions
- The notice wording (and the national-law name, deliberately absent per R-SEC-2 / ADR-002) is a
  placeholder for the business to confirm before launch (`screens.md` Assumptions, UC-007). Tests
  assert the three AC1 facts and the contact values, not a legal citation.
- `retentionMonths: 12` is a mapping constant mirroring `persistence.yaml`'s R-SRC-1 anonymisation
  deadline; it is not read from the database.
- A missing settings row yields the same `500` as `/slots` `/booking-form`; S-003 seeds the row and
  S-013 owns its settings UX, so no special handling is added here.
- The endpoint lives in a dedicated `app/api/privacy.py` router (registered in `app/main.py`) rather
  than `web_bff.py` to avoid colliding with the parallel S-010/S-026 edits — this is the reason the
  file count (8) exceeds the delivery plan's rough 5-file estimate.
- The P2 link and its `/privacy` URL are already built and tested in S-009; this story only swaps
  the `/privacy` placeholder for the real screen.

Status chosen: ready.