## X2 Audit trail

Cross-cutting: a record of who did what, when, for the actions the requirements say must be
attributable (logins, settings changes, data access or deletion).

Rules:
- **Same transaction as the change.** The audit row is written by the service in the
  transaction that makes the change; if the change rolls back, so does its audit row. A change
  with no audit row can't exist.
- **Append-only.** No update or delete except the retention job (X4); the application's database
  role may not update the table.
- **What a row holds.** `occurred_at` (UTC), the actor (account id or email), `event_type` from a
  fixed list in the model, `detail` (what changed: old and new values for settings; counts for
  bulk actions), `trace_id` (X1).
- **Minimal personal data.** A row about personal data records the action and how many records,
  not the data itself; a deletion's audit row never keeps what was deleted. Secrets never.
- **Retention** comes from the table's `retention` in `persistence.yaml` and is applied by X4.
- **Reading it** is an owner/admin action and is itself not audited unless the requirements say
  so.

```mermaid
sequenceDiagram
  participant A as api
  participant S as service
  participant R as repository
  participant D as database
  A->>S: change settings (actor from the session)
  S->>R: begin transaction
  S->>R: update settings
  S->>R: insert audit row (actor, event_type, old/new, trace_id)
  R->>D: COMMIT (both or neither)
```
