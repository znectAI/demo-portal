Draft: no reference implementation yet. `app/repository/audit.py:record(conn, actor, event_type,
detail)` takes the service's open transaction and fills `occurred_at` and `trace_id` itself;
`event_type` is the canonical model's enum. A migration grants the application role `INSERT`
and `SELECT` on the audit table only (no `UPDATE`); the retention job runs as the migration role.
