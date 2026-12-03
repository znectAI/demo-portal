Draft: no reference implementation yet. Jobs live in `app/jobs/<name>.py`, one function per job
taking `now`; APScheduler (or the platform's cron) calls them. The lock is a Postgres advisory
lock (`pg_try_advisory_lock(hashtext(job_name))`) taken through a repository function; finished
periods are rows in a `job_runs` table (`job`, `period`, `finished_at`, counts, `trace_id`).
Tests call the job function directly with a fixed `now`; no test waits for a scheduler.
