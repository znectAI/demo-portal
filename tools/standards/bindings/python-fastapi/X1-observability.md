Draft: no reference implementation yet (the first project's skeleton story becomes it).

- **`app/observability.py`** (the only module the other layers import for this): a
  `contextvars.ContextVar` holding the current trace id; `current_trace_id()`;
  `new_trace()` for jobs; a `logging.Formatter` that writes one JSON object per line with
  `time`, `level`, `trace_id`, `layer`, `event`, `message`, and masks personal data as the
  project's privacy ADR says.
- **api**: a middleware in `app/main.py` that reads a valid `traceparent` (else starts a trace),
  sets the context variable, writes one `info` line per request (method, route, status, ms), and
  returns `traceparent`. The exception handler's 500 problem+json carries only `traceId`.
- **web UI**: the BFF client creates a `traceparent` per call and sends it; an error view model
  shows the first 8 characters as the reference the user can quote.
- **repository**: tables that record events (audit, outbox, email or message log, inbound
  events) have a `trace_id` column filled from the context variable at insert.
- **outbox / jobs**: the outbox row keeps `trace_id`; the sending job restores it before the
  send, so the send and every retry log under the original request. A scheduled run starts its
  own trace with `new_trace()`.
- **integrations**: an `httpx` event hook adds `traceparent` (or the system's correlation field)
  to every outbound request and logs the response status and time under the trace.
- **health**: `app/api/health.py` with `/health/live` and `/health/ready` (a `SELECT 1` and the
  scheduler's last heartbeat).
