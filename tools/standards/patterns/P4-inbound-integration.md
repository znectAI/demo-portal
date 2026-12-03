## P4 Inbound integration

Accept a call from an external system, in its format, and apply it to canonical state.

```mermaid
sequenceDiagram
  participant X as External system
  participant A as api
  participant M as mapping
  participant S as service
  participant R as repository
  X->>A: POST event (partner format) + signature
  A->>A: verify signature (401 if invalid)
  A->>M: to_canonical(event)
  M-->>A: canonical event
  A->>S: apply(event)
  S->>S: check transition is allowed
  S->>R: save status change (transaction)
  S-->>A: applied | duplicate
  A-->>X: 200 (also for duplicates: idempotent)
  Note over S,A: transition not allowed → 409; unknown reference → 404
```
