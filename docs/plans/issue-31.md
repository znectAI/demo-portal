Status: ready

Use case: none
Criteria: none
Pattern: X1, X5
Spec impact: none

## Summary
Create the FastAPI project skeleton (P-ADR-005, the P-ADR-006 layer folders), the
ruff/import-linter/pytest tooling wired to the existing CI, and the backend half of P-ADR-007:
a traceparent middleware with a trace id in a context variable, one-JSON-line-per-request
logging that masks email/phone (ADR-002), two health endpoints, and the 500 problem+json
carrying only `traceId`. Configuration follows X5: a typed pydantic-settings `Settings` class
with required `DATABASE_URL`, loaded once at start-up, no `TEST_DATABASE_URL` fallback.

## Interfaces
Endpoints (JSON):
- `GET /health/live` → `200` `{"status": "ok"}`. Never touches the database.
- `GET /health/ready` → `200` `{"status": "ok"}` when `SELECT 1` succeeds against Postgres;
  else `503` `application/problem+json` `{"status": 503, "title": "not ready", "traceId": "<32 hex>"}`.
  No secrets, versions, or internals.

Trace (every request, health included):
- Inbound `traceparent` header in W3C form `00-<32hex>-<16hex>-<02hex>` is accepted when valid;
  otherwise a new trace starts. A new trace id is 32 hex chars.
- The response carries `traceparent: 00-<trace_id>-<16hex>-01` with the same trace id (span id
  is the inbound one when valid, else a fresh 16-hex value).
- One `info` JSON line per request: `time` (UTC ISO 8601), `level` ("info"), `trace_id`,
  `layer` ("api"), `event` ("request"), `message`, plus `route`, `status`, `ms`.

Unhandled exception:
- `500` `application/problem+json`, body exactly `{"traceId": "<32 hex>"}` — nothing else.

Python (importable names, exact signatures):
- `config.Settings` — a `pydantic_settings.BaseSettings` subclass; field `database_url: str`
  (env `DATABASE_URL`, required). `Settings()` raises `pydantic.ValidationError` naming
  `database_url` when the env var is unset. There is no `TEST_DATABASE_URL` fallback.
- `observability.current_trace_id() -> str`
- `observability.new_trace() -> str`
- `observability.mask_pii(text: str) -> str` — emails → `***@***`, phone-like digit runs → `***`
- `observability.JsonFormatter` — `logging.Formatter` emitting the one-line JSON record above
- `repository.db.ping(database_url: str) -> bool` — `SELECT 1`; `False` on connection error
- `service.health.is_ready(database_url: str) -> bool` — returns `repository.db.ping(database_url)`
- `api.health.create_health_router(settings: config.Settings) -> fastapi.APIRouter`
- `main.create_app(settings: config.Settings | None = None) -> FastAPI` — builds `Settings()`
  once when `settings` is `None` (the start-up path); registers the middleware, the 500
  exception handler, and the health router.

## Files to change
- `pyproject.toml` — `[project]` name, `requires-python = ">=3.12"`; `[tool.ruff]` (py312, line
  length 100, `E,F,I,B,UP`); `[tool.pytest.ini_options]` (`testpaths`, `markers = ["req: …"]`).
- `requirements.txt` — fastapi, uvicorn[standard], pydantic (v2), pydantic-settings, SQLAlchemy
  (2.x, Core), psycopg[binary], httpx.
- `requirements-dev.txt` — `-r requirements.txt` + pytest, ruff, import-linter, PyYAML, jsonschema.
- `.env.example` — `DATABASE_URL=postgresql+psycopg://postgres@localhost:5432/app` (safe placeholder).
- `app/__init__.py` and `app/{api,service,repository,integrations,mapping,jobs,canonical}/__init__.py`
  — empty package markers for the layer folders.
- `app/config.py` — `Settings` (pydantic-settings) with required `database_url`.
- `app/observability.py` — `ContextVar` trace id, `current_trace_id`, `new_trace`, `mask_pii`,
  `JsonFormatter`.
- `app/repository/db.py` — lazily built engine + `ping(database_url)`.
- `app/service/health.py` — `is_ready(database_url)`.
- `app/api/health.py` — `create_health_router(settings)` with the two health routes.
- `app/main.py` — `create_app(settings=None)`: builds `Settings()` once, wires middleware, the
  500 exception handler and the health router; module `app`.

Tests (no step owns them): `tests/conftest.py` (sets `DATABASE_URL` via
`os.environ.setdefault(..., "postgresql+psycopg://postgres@localhost:5432/app_test")`),
`tests/test_config.py`, `tests/test_health.py`, `tests/test_observability.py`.

`.importlinter` already lists every layer (`app.api` … `app.canonical`, incl. `app.observability`
and `app.config`) and the three library-ownership contracts, so it is not changed here.

## Size
Files: 22 (14 source + 4 tooling + 4 test)
Diff lines: ~470

## Steps
```yaml
- id: S1
  title: Scaffolding and tooling
  depends_on: []
  files: [pyproject.toml, requirements.txt, requirements-dev.txt, .env.example,
          app/__init__.py, app/api/__init__.py, app/service/__init__.py,
          app/repository/__init__.py, app/integrations/__init__.py, app/mapping/__init__.py,
          app/jobs/__init__.py, app/canonical/__init__.py]
  done_when: `ruff check .`, `ruff format --check .` and `lint-imports` pass and
    `python -c "import app"` succeeds.
- id: S2
  title: Configuration (X5)
  depends_on: [S1]
  files: [app/config.py]
  done_when: config tests pass — `Settings()` reads `DATABASE_URL`, and with it unset,
    `Settings()` raises naming the missing setting (no `TEST_DATABASE_URL` fallback consulted).
- id: S3
  title: Trace context and JSON logging
  depends_on: [S1]
  files: [app/observability.py]
  done_when: observability unit tests pass (32-hex ids, ContextVar round-trip, mask_pii masks
    email/phone, JsonFormatter emits one JSON line with time/level/trace_id/layer/event/message).
- id: S4
  title: Readiness chain and the health router
  depends_on: [S2, S3]
  files: [app/repository/db.py, app/service/health.py, app/api/health.py]
  done_when: `ping()`/`is_ready()` behave against the live Postgres (and report `False` on an
    unreachable URL), and the health router returns the documented 200/503 shapes.
- id: S5
  title: Composition root: middleware, 500 handler, wiring
  depends_on: [S4]
  files: [app/main.py]
  done_when: full HTTP behaviour holds — /health/live 200, /health/ready 200/503, traceparent
    echoed and logged under it, one JSON line per request, 500 problem+json `{"traceId": …}`,
    and `create_app()` with `DATABASE_URL` unset raises — and pytest, ruff and lint-imports are
    all green.
```

## Acceptance criteria
- **NFR-7** — `GET /health/live` answers `200 {"status": "ok"}` while the process is up;
  `GET /health/ready` answers `200 {"status": "ok"}` when Postgres answers `SELECT 1` and
  `503` problem+json with `status`/`title`/`traceId` only when it does not (the NFR-7 probe target).
- **P-ADR-007** — a request with a valid W3C `traceparent` runs under that trace id; one without
  (or with an invalid one) starts a new 32-hex trace; the response echoes `traceparent`.
- **NFR-10** — every request (health included) logs exactly one JSON line with `time`, `level`,
  `trace_id`, `layer`, `event`, `message` plus `route`, `status`, `ms`.
- **ADR-002** — customer emails and phone numbers are masked in every log line.
- **P-ADR-006 / P-ADR-007** — an unhandled exception returns `500 application/problem+json` with
  body exactly `{"traceId": "<32 hex>"}`.
- **X5** — `app/config.py` holds one typed `Settings` (pydantic-settings) with required
  `DATABASE_URL`, loaded once at start-up; a missing `DATABASE_URL` fails start-up naming the
  setting, and no `TEST_DATABASE_URL` fallback exists.
- **Constitution 13 / story tooling** — `ruff check`, `ruff format --check`, `lint-imports` and
  `pytest` pass, and import-linter holds the P-ADR-006 layering and library-ownership rules.

## Test plan
- NFR-7 — `tests/test_health.py::test_live_ok`, `::test_ready_ok`, `::test_ready_unavailable`
  (the last builds the router/app with an unreachable `DATABASE_URL` and asserts the 503 shape
  has no secrets or versions). Mark `@pytest.mark.req("NFR-7")`.
- P-ADR-007 — `tests/test_observability.py::test_valid_traceparent_is_reused`,
  `::test_invalid_traceparent_starts_new_trace`, `::test_missing_traceparent_starts_new_trace`,
  `::test_response_echoes_traceparent`. Mark `@pytest.mark.req("P-ADR-007")`.
- NFR-10 — `tests/test_observability.py::test_one_json_log_line_per_request` (captured records
  carry all required fields and the request's trace id). Mark `@pytest.mark.req("NFR-10")`.
- ADR-002 — `tests/test_observability.py::test_mask_pii` plus a log-line assertion that an
  email/phone in a message is masked. Mark `@pytest.mark.req("ADR-002")`.
- P-ADR-006 — `tests/test_observability.py::test_unhandled_exception_is_500_traceid_only`
  (a route added for the test that raises; body is exactly `{"traceId": …}`).
  Mark `@pytest.mark.req("P-ADR-006")`.
- X5 — `tests/test_config.py::test_settings_reads_database_url`,
  `::test_missing_database_url_fails_naming_setting` (monkeypatches `DATABASE_URL` away,
  asserts `Settings()`/`create_app()` raises naming it, and that `TEST_DATABASE_URL` is ignored).
  Mark `@pytest.mark.req("X5")`.
- Tooling — exercised by CI (`ruff check . && ruff format --check .`, `lint-imports`, `pytest -q`).

## Risks and assumptions
- `pydantic-settings` is a runtime dependency beyond P-ADR-005's list; it is required by the X5
  binding and ravivad's direction (the discussion), so it is treated as authorised.
- Health `/ready` checks only `SELECT 1`; the "scheduler is running" half of X1 is deferred to the
  jobs story (S-004+), so `/ready` means "database answers" until then.
- `Create_app` builds `Settings()` on the module import path via the composition root, so a missing
  `DATABASE_URL` surfaces as a `ValidationError` naming `database_url` (the env var is `DATABASE_URL`).
- Masking replaces the whole email/phone value (`***@***` / `***`); ADR-002 fixes *that* they are
  masked, not the replacement text, so this exact form is my assumption.
- File count is 22 vs the story's 14 estimate: the delta is the eight package markers and the
  four tooling files the "layer folders" and X5 requirements force.
- The CI job already runs `spec_check`, `ruff`, `lint-imports`, `pytest`, `detect-secrets` and
  `pip-audit`, self-activating when these files appear; no `.github/*` change is planned or needed.

Status chosen: ready.