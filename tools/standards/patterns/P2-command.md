## P2 Command

Change state under domain rules, in one transaction.

```mermaid
sequenceDiagram
  participant C as Consumer
  participant A as api
  participant M as mapping
  participant S as service
  participant R as repository
  participant D as Postgres
  C->>A: POST (consumer format)
  A->>M: to_canonical_command(request)
  M-->>A: canonical command
  A->>S: execute(command)
  S->>S: check invariants and rules
  S->>R: save (transaction begins)
  R->>D: INSERT / UPDATE (persisted subset only)
  R-->>S: saved entity (transaction commits)
  S-->>A: canonical result
  A->>M: to_<consumer>(result)
  A-->>C: 201 + body
  Note over S,A: rule violated → DomainError → 422 problem+json<br/>nothing is written
  Note over R,S: unique-key clash → repository Conflict → service raises a domain error (409 or 422)
  Note over A,M: the mapping names the failing field in the consumer's terms (fieldErrors / errors[])
```
