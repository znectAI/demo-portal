# Change requests

Every approved change to a signed-off baseline, written by the znectAI orchestrator. Append-only:
a row is never removed; a later CR may supersede an earlier one. "Entry" is the highest layer the
change touches; "Affects" is what it reopened (from the trace graph at approval).

| CR | Approved | Issue | Entry | Request | Affects | Approved by |
|---|---|---|---|---|---|---|
| CR-1 | 2026-11-30 | #12 | use_cases | Retire UC-005.AC4 (the Friday-blocked case where bookings are kept and the owner gets a list to phone about) and move the same behaviour, unchanged, to a new UC-005.AC5, so the old auto-cancel meaning of AC4 is no longer reused. Requirements and clarifications are not affected; only the numbering of | UC-005.AC4 | Ravi (business owner) |
| CR-2 | 2026-12-02 | #20 (by hand) | use_cases | Add the web screens to the design (screen list, navigation, wireframes, a view-model example per screen) and the two gaps they exposed: UC-007 for privacy requests (R-SEC-2: privacy notice, owner search, export and deletion by email) and UC-004.AC5 for creating the first owner account and enrolling the authenticator. Adopts P-ADR-007 (trace id end to end: overview Observability, trace_id on email_log, audit_log and the outbox, error references, EX-WEB-21) and P-ADR-008 (screens.md). Written by Claude Code at Ravi's request instead of the architect. | UC-004, UC-007 (new), screens.md (new), overview, consumers/web-ui, consumers/email-service, consumers/google-calendar, model/AuditLog, model/EmailLog, model/Appointment, persistence/email_log, persistence/audit_log | Ravi (business owner), on merge |
