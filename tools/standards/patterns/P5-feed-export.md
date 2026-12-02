## P5 Feed / export

Produce a file for a consumer on a schedule, from stored data.

```mermaid
sequenceDiagram
  participant T as Scheduler / CLI
  participant J as jobs
  participant S as service
  participant R as repository
  participant D as Postgres
  participant M as mapping
  participant F as Destination (file / storage)
  T->>J: run(feed date)
  J->>S: query(period, in canonical terms)
  S->>R: load matching entities
  R->>D: SELECT
  R-->>S: canonical entities
  S-->>J: canonical entities
  J->>M: to_feed_rows(entities)
  M-->>J: rows in feed format
  J->>F: write file atomically (temp file, then rename)
  Note over J,F: re-running for the same date overwrites the same file (idempotent)
```
