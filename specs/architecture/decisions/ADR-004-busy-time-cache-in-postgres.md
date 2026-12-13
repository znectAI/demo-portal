# ADR-004 Busy-time cache in Postgres

Status: Accepted
Requirements: R-SRC-4
Use cases: UC-001, UC-005, UC-006

## Context

R-SRC-4 allows the owner's Google free/busy times to be cached "in memory or a cache table" for
at most 5 minutes. The first busy-time cache (S-008) was a per-process in-memory store
(`app/service/busy_cache.py`). In a deployment the api process (which serves `GET /ui/api/slots`
and Confirm) and the scheduler process (which runs the busy-time poll) are separate
processes with no shared memory, so the slot list never saw the owner's busy times (non-working
hours, breaks and days off under C-2), the busy times the event-status poll adds, or the cached
fallback Confirm uses when Google is slow or unavailable (UC-001.AC9, R-INT-7). With a 5-minute
cache lifetime and a 5-minute poll, the scheduler's poll delay pushed the effective refresh past
the freshness window, so the cache could read stale between runs.

## Decision

Keep the busy times in a Postgres cache table so all processes read the same data.

- A new platform table `busy_cache` holds only each busy span's `start_time` and `end_time`, a
  `stamped_at` freshness stamp, and a surrogate `id`. No event titles, event ids or other details.
- The 5-minute freshness rule is unchanged: a value is fresh strictly inside
  `now - stamped_at < 5 minutes` and stale at or after the boundary, so a stale entry reads as
  absent exactly as the in-memory store did.
- The busy-time poll runs every 4 minutes (its interval plus the scheduler's 5-second poll delay
  is shorter than the 5-minute freshness window), so a fresh entry is always present before the
  previous one ages out. Each successful read replaces the table wholesale; a failed read leaves
  the table and its stamp untouched (R-INT-7).
- The event-status poll appends a moved event's new time through the same read-then-replace path.

## Consequences

- `specs/architecture/overview.md`'s "busy-time cache" assumption is updated: the forecast move to
  a shared table when the portal runs more than one process has happened.
- `specs/architecture/persistence.yaml` records `busy_cache` as a platform table under R-SRC-4.
- No new package or dependency and no import-linter change: the repository owns the SQL, the
  service owns the 5-minute freshness decision, so the existing database-owner and layering
  contracts are unchanged.