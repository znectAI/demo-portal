## P7 Scheduled job

Do work at a time of day or on an interval, with no request behind it: send due reminders, poll
an external system, build a daily summary, apply retention. (P6, events between services, is
reserved and not defined yet.)

Rules:
- **One run at a time.** A run takes a lock for its job name before it starts; a second scheduler
  or a slow previous run makes it skip, never run twice.
- **Idempotent per period.** A run knows which period or items it covers ("the daily update for
  2026-12-01", "reminders due up to 09:05") and records what it finished, so a repeat does
  nothing new.
- **Catch-up.** After downtime the next run covers everything missed since the last recorded
  period, up to a stated limit; older work is logged and skipped, not silently dropped.
- **Each item has its own outcome.** One failing item doesn't stop the run; it is retried or
  marked failed by the rules of the use case, and the run logs counts (done, skipped, failed).
- **Traced.** Each run starts its own trace (X1); items that came from a request keep that
  request's trace when it was stored with them (the outbox, X1).
- **Time zones.** A "07:00" schedule is in the time zone the requirements name; the run computes
  its period in that zone and stores UTC.

```mermaid
sequenceDiagram
  participant T as scheduler
  participant J as jobs
  participant R as repository
  participant S as service
  T->>J: tick (job name, now)
  J->>R: take lock for job name
  alt lock held elsewhere
    R-->>J: busy
    J->>J: log "skipped: already running"
  else lock taken
    J->>R: last finished period
    J->>S: run(periods since last, up to the catch-up limit)
    loop each due item
      S->>S: do the work (P2 command, P3 send via the outbox)
      S->>R: record the item's outcome (own transaction)
    end
    J->>R: record the period finished, release the lock
    J->>J: log counts: done, skipped, failed
  end
```
