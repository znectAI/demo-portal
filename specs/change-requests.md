# Change requests

Every approved change to a signed-off baseline, written by the znectAI orchestrator. Append-only:
a row is never removed; a later CR may supersede an earlier one. "Entry" is the highest layer the
change touches; "Affects" is what it reopened (from the trace graph at approval).

| CR | Approved | Issue | Entry | Request | Affects | Approved by |
|---|---|---|---|---|---|---|
| CR-1 | 2026-11-30 | #12 | use_cases | Retire UC-005.AC4 (the Friday-blocked case where bookings are kept and the owner gets a list to phone about) and move the same behaviour, unchanged, to a new UC-005.AC5, so the old auto-cancel meaning of AC4 is no longer reused. Requirements and clarifications are not affected; only the numbering of | UC-005.AC4 | Ravi (business owner) |
