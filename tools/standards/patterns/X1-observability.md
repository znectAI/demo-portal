## X1 Observability: trace id, logs, error references, health (P-ADR-007)

Cross-cutting: every use case runs inside it; the skeleton stories build it once.

- **Trace context.** The api accepts a valid W3C `traceparent` or starts a trace; the trace id
  lives in request-scoped context, never a function argument through the domain. Jobs start a
  trace per run (P7). The outbox stores `trace_id` with each row and the sender restores it, so
  a send and its retries log under the request that caused them. Outbound calls send
  `traceparent` (or the system's correlation field); inbound webhooks record the original trace
  id when the event carries it back.
- **Logs.** One JSON object per line: `time` (UTC), `level`, `trace_id`, `layer`, `event`,
  `message`, plus request fields (`route`, `status`, `ms`) or job fields (`job`, counts).
  Personal data is masked as the project's privacy decision says. `error` = a person must look;
  `warning` = handled failure; `info` = one line per request and per job run.
- **Error references.** Every error a user sees, other than a field message they can fix, shows
  the first 8 characters of the trace id. Unexpected errors are a 500 problem+json with only
  `traceId` (P-ADR-006).
- **Event tables.** Tables that record events (audit X2, outbox, email or message logs,
  inbound events) have a `trace_id` column.
- **Health.** `/health/live` (the process answers) and `/health/ready` (the database answers,
  the scheduler is running); no secrets or versions of dependencies in the response.
- **Alerts.** The project's monitoring requirement becomes rules over the logs and tables (error
  rate, outbox age, a missed scheduled run); each alert names the trace ids it counts.

```mermaid
sequenceDiagram
  participant W as web UI
  participant A as api
  participant S as service
  participant R as repository
  participant O as outbox sender
  participant X as external system
  W->>A: request (traceparent)
  A->>A: set trace context; log request line
  A->>S: command (no trace argument)
  S->>R: save entity + outbox row (trace_id)
  A-->>W: response (traceparent) or problem+json (traceId)
  O->>O: restore trace_id from the outbox row
  O->>X: send (traceparent)
  Note over A,X: every log line on this path carries the same trace_id
```
