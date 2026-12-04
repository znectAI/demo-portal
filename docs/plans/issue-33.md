Status: ready

Use case: none
Criteria: none
Pattern: X1
Spec impact: none

## Summary
Add the canonical model as Pydantic models + enums in `app/canonical` mirroring
`canonical.yaml` (proved by a conformance test), the SQLAlchemy Core repository with
row→canonical mappers, and Alembic migrations for the six tables — including the INV-1
partial unique index on `appointments.start_time WHERE status = 'Booked'` and the
`trace_id` columns on `email_log` and `audit_log` (the X1 event-table rule). No services,
BFF endpoints or jobs. The specs, the layers and `.importlinter` already cover this, so
nothing under `specs/` or `.importlinter` changes.

## Interfaces

Enums (`app.canonical.enums`, re-exported from `app.canonical`), all `str, enum.Enum`:
- `AppointmentStatus` = `Booked`, `Cancelled`
- `ReminderChoice` = `15_min`, `1_hour`, `24_hours`, `none`
- `ReminderStatus` = `Pending`, `Sent`, `Skipped`, `Failed`
- `GoogleSyncStatus` = `Pending`, `Synced`, `Failed`
- `EmailLogType` = `confirmation`, `reminder`, `daily_update`, `alert`
- `EmailLogStatus` = `Sent`, `Failed`, `Skipped`
- `GoogleConnectionStatus` = `connected`, `revoked`, `expired`
- `AuditEventType` = `login`, `settings_change`, `privacy_search`, `privacy_export`, `privacy_delete`

Pydantic models (`app.canonical.models`, re-exported from `app.canonical`; `datetime` fields
are UTC-aware, `*_time`/`created_at`/`occurred_at`/`scheduled_time`/`sent_time`/`locked_until`):

| Model | Required fields (type) | Optional fields (default `None`, not required) |
|---|---|---|
| `Appointment` | `reference: str`, `start_time: datetime`, `end_time: datetime`, `status: AppointmentStatus`, `customer_name: str`, `customer_email: str`, `reminder_choice: ReminderChoice`, `reminder_status: ReminderStatus`, `created_at: datetime`, `google_sync_status: GoogleSyncStatus`, `flagged: bool` | `customer_phone: str`, `note: str` (≤500), `reminder_due_time: datetime` (derived), `google_event_id: str` |
| `EmailLog` | `id: int`, `type: EmailLogType`, `recipient: str`, `scheduled_time: datetime`, `status: EmailLogStatus`, `attempts: int` | `appointment_reference: str`, `sent_time: datetime`, `trace_id: str` |
| `Settings` | `business_timezone: str`, `slot_length_minutes: Literal[15,30,45,60]`, `business_phone: str`, `business_address: str`, `owner_notification_email: str` | — |
| `OwnerAccount` | `email: str`, `password_hash: str`, `totp_secret: str`, `failed_login_count: int` | `locked_until: datetime` |
| `GoogleConnection` | `calendar_id: str`, `connection_status: GoogleConnectionStatus` | `oauth_refresh_token: str` |
| `AuditLog` | `id: int`, `occurred_at: datetime`, `actor_email: str`, `event_type: AuditEventType` | `detail: str`, `trace_id: str` |

`reminder_due_time` is a plain field (so it appears in `model_fields` for conformance), never
computed by the model; the repository mapper derives it: `15_min → start_time − 15m`,
`1_hour → start_time − 1h`, `24_hours → start_time − 24h`, `none → None`.

Repository (`app/repository/tables.py`):
- `metadata: sqlalchemy.MetaData` and six tables: `appointments` (PK `reference` text),
  `email_log` (PK `id` bigint identity), `settings` (single-row, no surrogate key), `owner_account`
  (PK `email` text), `google_connection` (PK `calendar_id` text), `audit_log` (PK `id` bigint
  identity). Column types mirror `persistence.yaml`: text→`sa.Text`, timestamptz→
  `sa.DateTime(timezone=True)`, integer→`sa.Integer`, boolean→`sa.Boolean`, bigint→`sa.BigInteger`.
- Partial unique index: `sa.Index(..., appointments.c.start_time, unique=True,
  postgresql_where=text("status = 'Booked'"))` named `uq_appointments_start_time_booked`.

Repository mappers (`app/repository/mappers.py`) — each takes a row `Mapping[str, Any]`
(SQLAlchemy Core `Row` or dict) and returns the canonical model, converting stored `text` to
the enum and deriving `reminder_due_time`; `trace_id` maps through as `str | None`:
`appointment_from_row`, `email_log_from_row`, `settings_from_row`, `owner_account_from_row`,
`google_connection_from_row`, `audit_log_from_row`.

Alembic: `alembic.ini` (`script_location = migrations`, no hardcoded URL), `migrations/env.py`
resolves the URL from `app.config.Settings().database_url` and sets
`target_metadata = app.repository.tables.metadata`, `migrations/versions/0001_initial_tables.py`
creates the six tables, the appointments UNIQUE on `reference` (its PK), and the partial unique
index. `alembic upgrade head` is the migration entry point.

## Files to change
- `app/canonical/enums.py` — the eight enums above.
- `app/canonical/models.py` — the six Pydantic models above.
- `app/canonical/__init__.py` — re-export the six models and eight enums (spec_check reads
  `app.canonical.<Name>`).
- `requirements.txt` — add `alembic` (P-ADR-005 names it in the backend stack).
- `app/repository/tables.py` — `metadata` + six tables + the INV-1 partial unique index.
- `alembic.ini` — Alembic config (empty `sqlalchemy.url`, overridden in `env.py`).
- `migrations/env.py` — URL from `app.config.Settings`; `target_metadata` from the repository.
- `migrations/script.py.mako` — the revision-file template.
- `migrations/versions/0001_initial_tables.py` — the initial migration.
- `app/repository/mappers.py` — the six row→canonical mappers.

Test files (belong to no step): `tests/test_canonical_conformance.py`,
`tests/test_migrations.py`, `tests/test_repository_mapping.py`, and `tests/conftest.py`
(add a session-scoped `applied_migrations` fixture that runs `alembic upgrade head` against
`DATABASE_URL` once).

## Size
Files: 14 (10 source/config + 4 test)
Diff lines: ~460

## Steps
```yaml
- id: S1
  title: Canonical models and enums
  depends_on: []
  files: [app/canonical/enums.py, app/canonical/models.py, app/canonical/__init__.py]
  done_when: "python -m tools.spec_check" reports no conformance errors (six classes present,
    field names and required match canonical.yaml) and tests/test_canonical_conformance.py passes.
- id: S2
  title: Repository schema and Alembic migrations
  depends_on: [S1]
  files: [requirements.txt, app/repository/tables.py, alembic.ini, migrations/env.py,
          migrations/script.py.mako, migrations/versions/0001_initial_tables.py]
  done_when: "alembic upgrade head" applies against Postgres and tests/test_migrations.py passes —
    six tables with the persistence.yaml columns/types, the INV-1 partial unique index behaves,
    and email_log/audit_log carry trace_id.
- id: S3
  title: Row-to-canonical mappers
  depends_on: [S2]
  files: [app/repository/mappers.py]
  done_when: tests/test_repository_mapping.py passes — each mapper returns its canonical model
    with enums, trace_id round-trips, and Appointment.reminder_due_time derives per reminder_choice.
```

## Acceptance criteria
- **P-ADR-002** — `app/canonical` has the six Pydantic models with exactly the canonical.yaml
  field names and required sets, and the eight enums with the canonical.yaml value lists; the
  conformance test proves it and `spec_check` reports no conformance errors.
- **persistence/* (six tables)** — `alembic upgrade head` creates `appointments`, `email_log`,
  `settings`, `owner_account`, `google_connection` and `audit_log` with the columns and types in
  `persistence.yaml`.
- **INV-1** — a partial unique index on `appointments.start_time WHERE status = 'Booked'` rejects
  a second Booked appointment at an occupied start time while allowing Booked + Cancelled to share it.
- **X1** — `email_log.trace_id` and `audit_log.trace_id` exist as nullable text columns and
  round-trip through their mappers.
- **P-ADR-006** — the repository exposes the six row→canonical mappers; `reminder_due_time` is
  derived from `start_time`/`reminder_choice` (null for `none`), and only `app.repository`
  imports SQLAlchemy.
- **Constitution 13/15 + layering** — `ruff check .`, `ruff format --check .`, `lint-imports`,
  `spec_check` and `pytest` all pass.

## Test plan
- P-ADR-002 — `tests/test_canonical_conformance.py::test_models_mirror_canonical_fields_and_required`
  and `::test_inline_enums_mirror_canonical_values` (both `@pytest.mark.req("P-ADR-002")`).
- six tables — `tests/test_migrations.py::test_tables_metadata_matches_persistence_yaml` (no DB)
  and `::test_upgrade_creates_six_tables_with_expected_columns` (inspector, after `alembic upgrade head`).
- INV-1 — `tests/test_migrations.py::test_partial_unique_index_exists`,
  `::test_second_booked_at_same_start_time_rejected`,
  `::test_cancelled_then_booked_same_start_time_allowed` (`@pytest.mark.req("INV-1")`).
- X1 — `tests/test_migrations.py::test_trace_id_columns_present` and
  `tests/test_repository_mapping.py::test_email_log_round_trip` / `::test_audit_log_round_trip`
  (`@pytest.mark.req("X1")`).
- P-ADR-006 — `tests/test_repository_mapping.py::test_appointment_reminder_due_time_derivation`
  and one `test_<entity>_from_row` per entity asserting enum conversion and every field
  (`@pytest.mark.req("P-ADR-006")`).
- Tooling — exercised by CI (`ruff`, `lint-imports`, `spec_check`, `pytest -q`).

## Risks and assumptions
- `app.repository` stays the only `app` layer importing `sqlalchemy`/`psycopg`; the `migrations/`
  package lives at the repo root (outside import-linter's `root_packages = app`) and imports
  `app.repository.tables`, so no `.importlinter` change is needed.
- `settings` is a single-row table with no surrogate key (persistence.yaml lists five columns only);
  its one-row discipline is the later settings service's job.
- Email fields are plain `str` (not `EmailStr`) to avoid the `email-validator` dependency; format
  validation is enforced at the booking mapping in S-009, not in the canonical model.
- `id` for `email_log`/`audit_log` is a bigint identity assigned by Postgres; the mapper is
  read-side (row→canonical), so inserts are left to later stories.
- Alembic is authorized by P-ADR-005 (backend stack), so adding it needs no further approval.

Status chosen: ready.