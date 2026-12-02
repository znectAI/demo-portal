> Source: znectAI standards v3, decisions/P-ADR-007-observability-trace-id.md. Do not edit here:
> amend it with a project ADR, or change the standard.

# P-ADR-007 Observability: one trace id from the screen to the database and every integration
Status: Accepted · 2026-12-02 · decided by Ravi (architect)

## Context
demo-portal's design (design-v1) masked and retained logs (its ADR-002) and P-ADR-006 said
which layer handles which error, but nothing connected one customer's request across the
layers. A booking that failed in the outbox an hour later, an email that bounced, or a 500 the
customer reported by phone could not be tied back to the request that caused it. The customer
also had nothing to quote when they called.

## Decision
1. **One trace id per request, W3C Trace Context.** The api accepts a valid `traceparent` header
   from the web UI or a caller, or starts a new trace. The trace id (32 hex characters) is held in
   a context variable for the request, never passed as a function argument through the domain.
2. **It crosses every interface.**

   | Interface | How the trace id travels |
   |---|---|
   | web UI → api | the web UI sends `traceparent` on every BFF call; the api returns `traceparent` and, on an error, `traceId` in the problem+json body |
   | api → service → repository | the context variable; every log line carries it |
   | repository → database | rows written for an audit, outbox, log or inbound event store it in a `trace_id` column; the session sets `application_name` to include it where the driver allows |
   | service → outbox → integration | the outbox row stores `trace_id`; the job that sends it restores it, so the send and its retries log under the original trace |
   | integrations → external system | sent as `traceparent` (or the system's own correlation field, named in its consumer spec) |
   | external system → api (webhooks) | the inbound event's id is logged with a new trace that records the original `trace_id` when the event carries it back (a message tag, a metadata field) |
   | scheduled jobs | each run starts its own trace |

3. **Structured logs.** One JSON object per line with at least `time` (UTC), `level`, `trace_id`,
   `layer`, `event` and `message`. Personal data is masked as the project's privacy ADR says.
   Levels: `error` for a failure a person must look at, `warning` for a handled failure (a retry,
   a refused request), `info` for one line per request and per job run, `debug` off in production.
4. **Errors carry a reference.** Every error the user sees, other than a message on a form field
   they can fix themselves, shows a short reference: the first 8 characters of the trace id
   ("Please quote 4bf92f35 if you call"). The api's 500 problem+json
   has no internals, only `traceId` (P-ADR-006).
5. **Each design says how.** The architecture overview has an `## Observability` section: how
   the trace crosses each of the project's interfaces (naming every consumer spec), the log
   fields beyond the minimum, which tables carry `trace_id`, the reference users see, and the
   alerts. The pattern catalogue holds the code.

## Consequences
- One search by trace id shows a request's whole path, including outbox sends that happened
  later and the external system's response.
- Tables that record events (audit, outbox, email or message logs, inbound events) gain a
  `trace_id` column; business entities don't.
- A little foundation code: the middleware, the log formatter, the outbox carry-over and the
  HTTP-client hook. It belongs in the project skeleton story, before any use case is built.
- Existing projects adopt it with a project ADR and a retrofit story; new projects start with it.
