Status: ready

Use case: UC-007
Criteria: UC-007.AC2, UC-007.AC3, UC-007.AC4, UC-007.AC5
Pattern: P1, P2, X4
Spec impact: none

## Summary
Build the owner-only O3 privacy-requests backend (search by email, CSV export, delete with
the S-021 anonymise routine + email-log delete, refused while an upcoming Booked appointment
remains) and the React O3 screen at `/owner/privacy`. Every action is audited with owner,
time, action and appointment count, never the customer's email. No spec change: UC-007, the
canonical `privacy_*` event types, persistence and EX-WEB-18/19/20 already fix everything.

## Interfaces

Repository (only `app.repository` imports SQLAlchemy):
```python
# app/repository/appointments.py
def load_by_email(conn: Connection, email: str) -> list[Appointment]
    # case-insensitive match, ordered by start_time asc then reference; anonymised rows
    # (email "[removed]") never match, so a search after delete finds nothing.

# app/repository/email_log.py
def delete_by_recipient(conn: Connection, recipient: str) -> int
    # delete every email_log row to recipient (case-insensitive), caller's txn; count returned.

# app/repository/retention.py  (refactor to share the transform inside a transaction)
def anonymise_appointments_in(conn: Connection, *, references: Sequence[str]) -> int
def anonymise_appointments(database_url: str, *, references: Sequence[str]) -> int  # unchanged sig
```

Service (`app/service/privacy.py`, no FastAPI/SQLAlchemy; uses `db.transaction`):
```python
@dataclass(frozen=True) class PrivacySearch:
    appointments: list[Appointment]; can_delete: bool; delete_blocked_reason: str | None
class DeleteBlocked(Exception)  # message fixed below
@dataclass(frozen=True) class DeleteResult:
    anonymised_count: int; email_log_deleted: int

def search(database_url, email, actor_email, now) -> PrivacySearch
def export_appointments(database_url, email, actor_email) -> list[Appointment]
def delete(database_url, email, actor_email, now) -> DeleteResult
```
Upcoming = `status == Booked and start_time >= now`. `search` writes a `privacy_search`
audit row (detail = appointment count); `export_appointments` writes `privacy_export`;
`delete` — in **one** transaction — raises `DeleteBlocked` (nothing written) if any
appointment is upcoming, else `anonymise_appointments_in` + `delete_by_recipient` +
`privacy_delete` audit row (detail = appointment count) and returns `DeleteResult`.

Mapping (`app/mapping/web_ui.py`) — take appointment dicts with canonical snake_case keys
(the examples' shape; the api passes `appointment.model_dump()`), byte-for-byte EX-WEB-18/19/20:
```python
def to_privacy_search_view(*, email, now, timezone, appointments) -> dict
def to_privacy_export(*, appointments, timezone) -> dict
def to_privacy_delete_result_view(*, email, anonymised_count, email_log_deleted) -> dict
```
`to_privacy_search_view` lower-cases `email`, preserves input order, sets `upcoming` per the
rule above, `canDelete = not any(upcoming)`, and `deleteBlockedReason` to
`"This customer has an upcoming appointment. Cancel it in Google Calendar first, then delete."`
when blocked else `None`. Empty search → same shape with `count: 0`, `appointments: []`,
`canDelete: true`, `deleteBlockedReason: null`. `to_privacy_export` returns exactly
`{fileName: "customer-data.csv", header: [reference, date_time, status, name, email, phone,
note, reminder, created], rows: [...]}` with `date_time`/`created` as local `%Y-%m-%d %H:%M`
and `reminder` via the EX-WEB-7 labels (15_min→"15 minutes before", 1_hour→"1 hour before",
24_hours→"24 hours before", none→"No reminder"). `to_privacy_delete_result_view` reproduces
EX-WEB-20's `notice` sentence verbatim.

API (owner-only via `require_role("owner")`, added to `app/api/privacy.py`, registered in
`app/main.py` under `/ui/api`), all returning problem+json on error (RFC 9457):
- `GET /ui/api/privacy/search?email=<email>` → `200` EX-WEB-18 view; `401` no/expired session;
  `422` missing/blank `email`.
- `GET /ui/api/privacy/export?email=<email>` → `200` `text/csv; charset=utf-8`,
  `Content-Disposition: attachment; filename="customer-data.csv"` (header row + one row per
  appointment); `401`; `422` blank email.
- `POST /ui/api/privacy/delete` body `{"email": "<email>"}` → `200` EX-WEB-20 view; `422`
  `{"status":422,"title":"This customer has an upcoming appointment. Cancel it in Google
  Calendar first, then delete."}` when blocked; `401`; `403` missing/wrong `X-CSRF-Token`;
  `422` missing email.

CSV serialisation lives in the api (stdlib `csv`), not the mapping: the exporter runs
`to_privacy_export` (unchanged EX-WEB-19) and writes its `header` + `rows` to the response.
Before writing, every data cell is passed through a module helper
`_neutralise_csv_cell(value: str) -> str` that prefixes a single `'` when the first
character is one of `=`, `+`, `-`, `@`, `\t`, `\r`, **except** a `+`-led cell that is a
plain phone number (matches `\+\d[\d\s().-]*`, e.g. `+1 (555) 123-4567`). Empty/`None`
cells and the fixed `header` row are never prefixed; the EX-WEB-19 dict is untouched.

Web: `web/src/lib/privacy.ts` exposes `searchPrivacy`, `exportPrivacy` (fetch CSV → object-URL
download) and `deletePrivacy`; `web/src/screens/PrivacyRequests.tsx` renders the O3 search
form, the appointment rows, the no-match text `"No appointments found for that email."`, the
delete-by-confirm step, the blocked reason and the EX-WEB-20 notice; `web/src/App.tsx` swaps
the placeholder for `<PrivacyRequests />`.

## Files to change
- `app/repository/retention.py` — add `anonymise_appointments_in`; wrapper delegates.
- `app/repository/appointments.py` — add `load_by_email`.
- `app/repository/email_log.py` — add `delete_by_recipient`.
- `app/service/privacy.py` — new search/export/delete + audit.
- `app/mapping/web_ui.py` — `to_privacy_search_view`, `to_privacy_export`, `to_privacy_delete_result_view`.
- `app/api/privacy.py` — `create_privacy_requests_router` (extends the existing notice module) plus the CSV writer and `_neutralise_csv_cell` formula guard.
- `app/main.py` — register the owner router.
- `web/src/lib/privacy.ts` — new BFF helpers.
- `web/src/screens/PrivacyRequests.tsx` — new O3 screen.
- `web/src/App.tsx` — route to the real screen.
- `tests/test_privacy_requests.py` — HTTP + service tests (AC2–AC5).
- `web/src/screens/PrivacyRequests.test.tsx` — O3 render tests.

## Size
Files: 12
Diff lines: ~480 (tests included)

## Steps
```yaml
- id: S1
  title: Repository reads/writes
  depends_on: []
  files: [app/repository/retention.py, app/repository/appointments.py, app/repository/email_log.py]
  done_when: Seeded rows prove load_by_email (case-insensitive, ordered, skips anonymised),
    delete_by_recipient (case-insensitive) and anonymise_appointments_in (same columns as the
    12-month rule, idempotent) against Postgres.
- id: S2
  title: Privacy service
  depends_on: [S1]
  files: [app/service/privacy.py]
  done_when: service-level tests prove search/export list only that email (any status), audit
    privacy_search/privacy_export with the count, and delete anonymises + deletes email-log +
    audits in one transaction or raises DeleteBlocked on an upcoming Booked appointment.
- id: S3
  title: EX-WEB-18/19/20 mappings
  depends_on: []
  files: [app/mapping/web_ui.py]
  done_when: The generic consumer-examples runner maps EX-WEB-18, EX-WEB-19 and EX-WEB-20
    byte-for-byte.
- id: S4
  title: Owner-only BFF routes
  depends_on: [S2, S3]
  files: [app/api/privacy.py, app/main.py]
  done_when: HTTP tests pass — 401 without a session, 403 without CSRF on delete, search view
    shape, CSV content-type/filename/rows (with `=`/`+`/`-`/`@`/tab/CR-led cells prefixed and
    phone numbers left alone), delete result and the 422 blocked message.
- id: S5
  title: O3 screen
  depends_on: [S4]
  files: [web/src/lib/privacy.ts, web/src/screens/PrivacyRequests.tsx, web/src/App.tsx]
  done_when: UI tests render search results, the no-match text, the blocked/notice states, the
    delete confirm and trigger the CSV download; `/owner/privacy` resolves inside RequireAuth.
```

## Acceptance criteria
1. **UC-007.AC2** Search is case-insensitive, lists only that email's appointments (past,
   upcoming, cancelled) with date/time, status, name, phone, note; no match reports no results.
2. **UC-007.AC3** Download returns a CSV of every stored field (reference, date_time, status,
   name, email, phone, note, reminder, created), with any cell that starts `=`, `+`, `-`, `@`,
   tab or CR neutralised by a `'` prefix — except plain phone numbers — so a name or note
   cannot inject a spreadsheet formula.
3. **UC-007.AC4** Delete anonymises every appointment's name/email/phone/note as S-021 and
   deletes the email-log rows, and a re-search finds nothing; an upcoming Booked appointment
   refuses with the cancel-in-Google message and changes nothing.
4. **UC-007.AC5** Search/download/delete write an audit row with owner, time, action and
   appointment count, never the customer's email.

## Test plan
- **AC2** `tests/test_privacy_requests.py` `@pytest.mark.req("UC-007.AC2")`: seed three rows
  for `customer@example.com` (one past, one upcoming Booked, one Cancelled) plus other
  customers; search `"Customer@Example.com"` → `count: 3`, exactly those references, each with
  dateTime/status/name/phone/note, no other customer's fields; search a missing email → `count:
  0`. `PrivacyRequests.test.tsx` `[UC-007.AC2]` renders the rows and the no-match message.
- **AC3** `tests/test_privacy_requests.py` `@pytest.mark.req("UC-007.AC3")`: `GET
  /ui/api/privacy/export` returns `text/csv`, filename `customer-data.csv`, header + the three
  rows with every stored field, local date_times and the mapped reminder label. A second test
  seeds a formula in the name (`=1+1` or `=HYPERLINK(...)`) and the note (e.g. `-cmd|...`),
  plus a `+1 (555) 123-4567` phone, and asserts the name/note cells arrive prefixed with `'`
  and the phone is unchanged.
- **AC4** `tests/test_privacy_requests.py` `@pytest.mark.req("UC-007.AC4")`: (a) email with no
  upcoming → delete 200, DB shows name/email `[removed]`, phone/note NULL, email_log gone,
  re-search `count: 0`; (b) email with an upcoming Booked row → delete 422 with the message and
  every row unchanged.
- **AC5** `tests/test_privacy_requests.py` `@pytest.mark.req("UC-007.AC5")`: after search,
  export and delete, `audit_log` holds `privacy_search`/`privacy_export`/`privacy_delete` rows
  with `actor_email` = owner, a non-null `occurred_at`, `detail` = the appointment count, and
  the customer email absent from every column.
- **EX-WEB-18/19/20** `tests/test_consumer_examples.py` (generic runner) asserts the three
  mappings byte-for-byte once they exist.

## Risks and assumptions
- `anonymise_appointments` (S-021) currently opens its own transaction; S1 refactors it into a
  connection-taking form so the delete can anonymise, delete email-log and audit atomically
  (X2), keeping the existing signature for S-021 callers/tests.
- The empty-search "no match" string is a UI constant (screens.md), not part of EX-WEB-18, so
  the backend returns `count: 0` and the UI renders the text; the AC2 backend test asserts the
  empty shape.
- CSV serialisation happens in the api (stdlib `csv`), not the mapping, because EX-WEB-19's
  output is the fixed header/rows dict the generic runner checks; the formula guard lives
  beside the writer for the same reason, so the EX-WEB-19 example (whose `+`-led phone is a
  plain number) reports byte-for-byte while the API's emitted CSV is neutralised.
- The audit `detail` is the appointment count as a string (X2 "counts for bulk actions"); the
  owner's email is distinct from the customer's, so the audit never contains the customer email.

Status: ready.