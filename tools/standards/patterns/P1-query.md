## P1 Query

Read canonical data and return it in a consumer's format. No writes, no transaction beyond a
read.

```mermaid
sequenceDiagram
  participant C as Consumer (web UI / API client)
  participant A as api
  participant S as service
  participant R as repository
  participant D as Postgres
  participant M as mapping
  C->>A: GET resource (consumer identifiers)
  A->>S: get(canonical identifiers)
  S->>R: load
  R->>D: SELECT
  D-->>R: rows
  R-->>S: canonical entity (derived fields computed)
  S-->>A: canonical entity
  A->>M: to_<consumer>(entity)
  M-->>A: consumer format
  A-->>C: 200 + body
  Note over R,S: no row → repository NotFound → service raises a domain NotFound
  Note over A,M: domain error → mapping error shape → api serializes 404 problem+json
```
