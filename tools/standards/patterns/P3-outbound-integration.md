## P3 Outbound integration

Send canonical data to an external system in its format. Never inside the domain
transaction; safe to repeat.

```mermaid
sequenceDiagram
  participant S as service
  participant I as integrations
  participant M as mapping
  participant X as External system
  participant R as repository
  S->>I: send(canonical entity)
  I->>M: to_partner(entity)
  M-->>I: partner payload
  I->>X: POST payload + Idempotency-Key (stable per entity)
  alt accepted
    X-->>I: 2xx + partner reference
    I-->>S: partner reference
    S->>R: record reference + status change (own transaction)
  else timeout / 5xx
    X-->>I: error
    I-->>S: TemporaryFailure (after bounded retries)
    S->>S: leave state unchanged; retry job picks it up later
  else 4xx
    X-->>I: rejected
    I-->>S: PermanentFailure
    S->>R: record failure for a human (no retry)
  end
```
