Status: ready

Use case: UC-004
Criteria: EX-WEB-6, EX-WEB-17
Pattern: P2
Spec impact: none

## Summary
`update_settings` currently accepts any text for `owner_notification_email`. Add an
`email-validator` check (`check_deliverability=False`) that refuses an empty or malformed
address on the first save and on every later one, writing nothing; the `("owner_notification_email",
"invalid_email")` pair reuses the EX-WEB-6 field-error path to surface the message under
`notificationEmail`. The address is stored exactly as typed.

## Interfaces
- `app.service.settings.update_settings(database_url: str, actor_email: str, command: SettingsCommand) -> Settings`
  — signature and success behaviour unchanged. It now also raises `InvalidSettings`
  carrying `("owner_notification_email", "invalid_email")` when `command.owner_notification_email`
  is empty or not a valid address per `email_validator.validate_email(value, check_deliverability=False)`
  (no network/DNS call; `EmailNotValidError` → invalid). The check runs unconditionally, on the
  first save and on re-saves, alongside the slot-length and time-zone checks; when raised, no
  settings row is written or changed and no audit row is recorded. On success the stored
  `owner_notification_email` equals `command.owner_notification_email` verbatim (never the
  validator's normalised form). A new private helper `_is_valid_email(value: str) -> bool` does
  the check.
- `app.mapping.web_ui.to_field_errors_view(errors)` — unchanged signature. Its `_FIELD_ERROR_MESSAGES`
  gains one entry: `("owner_notification_email", "invalid_email")` → `("notificationEmail",
  "Enter a valid email address, like name@example.com.")`.
- `POST /ui/api/settings` — on an invalid/empty `notificationEmail` returns `422` with body
  `{"fieldErrors": {"notificationEmail": "Enter a valid email address, like name@example.com."}}`;
  a valid save still returns `200` with the EX-WEB-16 view. A save with both an invalid address
  and an invalid slot length reports both `fieldErrors` keys.

## Files to change
Source:
- `requirements.in` — add `email-validator`.
- `requirements.txt` — add `dnspython==2.8.0` and `email-validator==2.4.0` in alphabetical place
  (after `cryptography`, before `fastapi`); leave every other pin unchanged.
- `requirements-dev.txt` — the same two pins, same alphabetical place.
- `app/service/settings.py` — import `email_validator`; add `_is_valid_email` and append
  `("owner_notification_email", "invalid_email")` to the error list in `update_settings`; update
  the module and `update_settings` docstrings.
- `app/mapping/web_ui.py` — add the `("owner_notification_email", "invalid_email")` pair to
  `_FIELD_ERROR_MESSAGES`; fix the now-stale "Only these three map" comment.

Tests (no step):
- `tests/test_owner_settings.py` — invalid (no `@`) and empty address refused with the
  `("owner_notification_email", "invalid_email")` pair, settings and audit log unchanged; the
  first-save (no row) case; both invalid address + invalid slot length report both pairs; a valid
  address (including a mixed-case one) saves verbatim.
- `tests/test_owner_settings_api.py` — `POST /ui/api/settings` returns `422` with
  `fieldErrors.notificationEmail` and the EX-WEB-6 message; a valid save still returns `200`.
- `tests/test_web_ui_mapping.py` — `to_field_errors_view` maps `("owner_notification_email",
  "invalid_email")` to `notificationEmail` with the EX-WEB-6 message.

## Size
Files: 8 (5 source, 3 test)
Diff lines: ~60 added and changed (two pinned-package blocks, one new pair, one validation
helper plus tests)

## Steps
```yaml
- id: S1
  title: Add and pin the email-validator dependency
  depends_on: []
  files: [requirements.in, requirements.txt, requirements-dev.txt]
  done_when: >
    The environment resolves and installs email-validator==2.4.0 and dnspython==2.8.0
    (python -c "from email_validator import validate_email" succeeds) and the existing
    backend suite is still green with no code changes yet.
- id: S2
  title: Validate the notification address in the settings command
  depends_on: [S1]
  files: [app/service/settings.py, app/mapping/web_ui.py]
  done_when: >
    The settings service and API tests above pass (invalid/empty address refused with the
    field error, no settings or audit write; valid saves verbatim), the mapping test for the
    new pair passes, and the full backend suite is green.
```

## Acceptance criteria
- **EX-WEB-6** — `update_settings` refuses an empty or malformed `owner_notification_email`
  (no `@`, empty) by raising `InvalidSettings([("owner_notification_email", "invalid_email")])`
  and writes nothing (settings unchanged, no audit row), and
  `to_field_errors_view` maps that pair to `notificationEmail` with "Enter a valid email
  address, like name@example.com.".
- **EX-WEB-6 / EX-WEB-17** — `POST /ui/api/settings` answers `422` with
  `fieldErrors.notificationEmail` and that message; a save with both an invalid address and an
  invalid slot length reports both `notificationEmail` and `slotLengthMinutes`.
- **EX-WEB-17** — a valid `notificationEmail` saves as before: `200`, the EX-WEB-16 view carries
  the saved `notificationEmail`, and the stored `owner_notification_email` is the address as
  typed (a mixed-case address is not normalised).

## Test plan
- **EX-WEB-6** — `tests/test_owner_settings.py`: invalid and empty address raise
  `InvalidSettings([("owner_notification_email", "invalid_email")])` with `_load_settings`
  and `_audit_rows` unchanged, including when no settings row exists; the both-errors case
  returns both pairs. `tests/test_web_ui_mapping.py`: the new `("owner_notification_email",
  "invalid_email")` pair maps to `{"fieldErrors": {"notificationEmail": "…"}}`.
- **EX-WEB-6 / EX-WEB-17** — `tests/test_owner_settings_api.py`: `POST /ui/api/settings` with
  `notificationEmail: "not-an-email"` (and with `slotLengthMinutes: 20` together) returns `422`
  with `fieldErrors.notificationEmail` (and `slotLengthMinutes`).
- **EX-WEB-17** — `tests/test_owner_settings.py` saves a mixed-case address and asserts the
  stored row equals the typed value; `tests/test_owner_settings_api.py` re-posts a valid address
  and asserts `200` with `notificationEmail` echoed back.

## Risks and assumptions
- `email_validator` top-level import pulls in `dnspython`; it is pinned even though
  `check_deliverability=False` means no DNS lookup is ever performed at save time.
- The check is added in the same `errors` list that already raises `InvalidSettings` before any
  insert/update, so "writes nothing" falls out of the existing single-transaction flow; the
  implementer must add it unconditionally (not gated on `existing is None`) so re-saves are also
  refused.
- No spec files change and no change request is needed: the signed canonical model already marks
  `Settings.owner_notification_email` `format: email`, and EX-WEB-6 / EX-WEB-17 already define the
  field-error message and command shape. Shared EX-WEB-6 message text — not a new string.
- The both-errors field-order in `InvalidSettings.errors` is a list; the api serialises it into an
  unordered `fieldErrors` dict, so tests assert membership, not list order.

Status chosen: ready.