Status: ready

Use case: none
Criteria: none
Pattern: X1
Spec impact: none

## Summary
Create the FastAPI project skeleton (P-ADR-005 layers of P-ADR-006), the ruff/import-linter/
pytest tooling wired to the existing CI, and the backend half of P-ADR-007: a traceparent
middleware with a trace id in a context variable, one-JSON-line-per-request logging that masks
email/phone (ADR-002), two health endpoints, and the 500 problem+json carrying only `traceId`.

## Interfaces
Endpoints (all JSON):
- `GET /health/live` → `200` `{"status": "ok"}`. Never touches the database.
- `GET /health/ready` → `200` `{"status": "ok"}` when `SELECT 1` succeeds against Postgres;
  else `503` `application/problem+json` `{"status": 503, "title": "not ready", "traceId": "<32 hex>"}`.
  No secrets, versions, or internals.

Trace (every request, health included):
- Inbound `traceparent` header W3C form `00-<32hex>-<16hex>-<2hex>` is accepted when valid;
  otherwise a new trace starts. New trace id = 32 hex chars.
- Response carries a `traceparent` header (`00-<32hex>-<16hex>-01`) with the same trace id.
- One `info` JSON line per request: `time` (UTC ISO 8601), `level` ("info"), `trace_id`,
  `layer` ("api"), `event`, `message`, plus `route`, `status`, `ms`.

Unhandled exception:
- `500` `application/problem+json`, body exactly `{"traceId": "<32 hex>"}` — nothing else.

Python functions:
- `observability.current_trace_id() -> str`
- `observability.new_trace() -> str`
- `observability.mask_pii(text: str) -> str` — replaces emails with `***@***`, phone-like digit
  runs with `***`
- `observability.JsonFormatter` — emits the one-line JSON record above
- `config.database_url -> str` — `DATABASE_URL`, else `TEST_DATABASE_URL`; `RuntimeError` naming
  the missing var if neither is set
- `repository.db.ping() -> bool` — `SELECT 1` on a lazily built engine; catches connection errors
- `service.health.is_ready() -> bool` — returns `repository.db.ping()`
- `main.create_app() -> FastAPI` — registers the middleware, the 500 exception handler, and the
  health router

## Files to change
- `pyproject.toml` — `[project]` name/`requires-python = ">=3.12"`; `[tool.ruff]` (py312, line
  length 100, `E,F,I,B,UP`); `[tool.pytest.ini_options]` (`testpaths`, `markers = ["req: ..."]`).
- `requirements.txt` — fastapi, uvicorn[standard], pydantic (v2), SQLAlchemy (2.x, Core),
  psycopg[binary], httpx.
- `requirements-dev.txt` — `-r requirements.txt` + pytest, ruff, import-linter, PyYAML, jsonschema.
- `.importlinter` — authored here: the P-ADR-006 layer order and the three library-ownership
  contracts (repository owns SQLAlchemy/psycopg, integrations own httpx, api+main own FastAPI).
- `app/__init__.py` and `app/{api,service,repository,integrations,mapping,jobs,canonical}/__init__.py`
  — empty package markers for the layer folders.
- `app/observability.py` — `ContextVar` trace id, `current_trace_id`, `new_trace`, `mask_pii`,
  `JsonFormatter`.
- `app/config.py` — `database_url` from the environment.
- `app/repository/db.py` — lazy engine + `ping()`.
- `app/service/health.py` — `is_ready()`.
- `app/api/health.py` — router with the two health routes.
- `app/main.py` — `create_app()`: middleware, 500 exception handler, health router; module `app`.

Tests (no step owns them): `tests/conftest.py`, `tests/test_health.py`,
`tests/test_observability.py`.

## Size
Files: 21 (18 source/tooling + 3 test)
Diff lines: ~450

## Steps
```yaml
- id: S1
  title: Scaffolding and tooling
  depends_on: []
  files: [pyproject.toml, requirements.txt, requirements-dev.txt, .importlinter,
          app/__init__.py, app/api/__init__.py, app/service/__init__.py,
          app/repository/__init__.py, app/integrations/__init__.py, app/mapping/__init__.py,
          app/jobs/__init__.py, app/canonical/__init__.py]
  done_when: `ruff check .`, `ruff format --check .` and `lint-imports` pass and
    `python -c "import app"` succeeds.
- id: S2
  title: Trace context and JSON logging
  depends_on: [S1]
  files: [app/observability.py]
  done_when: observability unit tests pass (32-hex ids, ContextVar round-trip, mask_pii masks
    email/phone, JsonFormatter emits one JSON line with time/level/trace_id/layer/event/message).
- id: S3
  title: Settings, readiness and the health router
  depends_on: [S2]
  files: [app/config.py, app/repository/db.py, app/service/health.py, app/api/health.py]
  done_when: repository.db.ping() and service.health.is_ready() behave against the live Postgres,
    and the health router's routes return the documented shapes.
- id: S4
  title: Composition root: middleware, 500 handler, wire-up
  depends_on: [S3]
  files: [app/main.py]
  done_when: full HTTP behaviour holds — /health/live 200, /health/ready 200/503, traceparent
    echoed and logged under it, one JSON line per request, 500 problem+json {"traceId": ...} —
    and pytest, ruff and lint-imports are all green.
```

## Acceptance criteria
1. `GET /health/live` answers `200 {"status": "ok"}` while the process is up (X1; NFR-7's probe
   target).
2. `GET /health/ready` answers `200` when Postgres answers `SELECT 1`, and `503` problem+json with
   `status`/`title`/`traceId` only when it does not (X1).
3. A request with a valid W3C `traceparent` logs under that trace id; a request without one (or
   with an invalid one) starts a new 32-hex trace; the response echoes `traceparent`
   (P-ADR-007).
4. Every request (health included) logs exactly one JSON line with `time`, `level`, `trace_id`,
   `layer`, `event`, `message` + `route`, `status`, `ms` (P-ADR-007; NFR-10).
5. Customer emails and phone numbers are masked in every log line (ADR-002).
6. An unhandled exception returns `500 application/problem+json` with body exactly
   `{"traceId": "<32 hex>"}` (P-ADR-006 rule 3, P-ADR-007 rule 4).
7. `ruff check`, `ruff format --check`, `lint-imports` and `pytest` pass, and import-linter holds
   the P-ADR-006 layering and library-ownership rules (constitution 13; story "pyproject with ruff,
   import-linter and pytest").

## Test plan
- AC1 — `tests/test_health.py::test_live_ok` (`@pytest.mark.req("NFR-7")`).
- AC2 — `tests/test_health.py::test_ready_ok` and `::test_ready_unavailable` — the latter against
  a stopped/unreachable Postgres, asserting the 503 shape has no secrets or versions.
- AC3 — `tests/test_observability.py::test_valid_traceparent_is_reused`,
  `::test_missing_traceparent_starts_new_trace`, `::test_response_echoes_traceparent`.
- AC4 — `tests/test_observability.py::test_one_json_log_line_per_request` (captured log records
  carry all required fields and the request's trace_id).
- AC5 — `tests/test_observability.py::test_mask_pii` and a log-line assertion that an email/phone in
  a message is masked (ADR-002).
- AC6 — `tests/test_observability.py::test_unhandled_exception_is_500_traceid_only` (a route added
  for the test that raises; assert the body is exactly `{"traceId": ...}`).
- AC7 — exercised by CI (`ruff check . && ruff format --check .`, `lint-imports`, `pytest -q`).

## Risks and assumptions
- Health `/ready` checks only `SELECT 1` now; the "scheduler is running" part of X1 is deferred to
  the jobs story (S-004+), so `/ready` means "database answers" until then.
- Health readiness reaches the DB as `api → service.health → repository.db` so import-linter holds
  the plain `api → service → repository` chain (no api→repository exception).
- `DATABASE_URL` falls back to `TEST_DATABASE_URL` because CI's test job supplies the latter; a
  separate settings object (X5) arrives with a later story, not here.
- Masking replaces the whole email/phone value (`***@***` / `***`) — ADR-002 fixes *that* they are
  masked, not the replacement text, so this exact form is my assumption.
- File count is 21 vs the story's 14 estimate: the delta is the eight one-line package markers the
  "layer folders" requirement forces.

Status chosen: ready.