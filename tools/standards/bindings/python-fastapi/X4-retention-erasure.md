Draft: no reference implementation yet. One P7 job, `app/jobs/retention.py`, runs every rule
from a table in `app/repository/retention.py` that mirrors `persistence.yaml`'s `retention`
lines (a test asserts the two agree). Anonymisation writes a fixed marker (`"[removed]"`) to
text fields and `NULL` to optional ones. Subject requests: `app/service/privacy.py` (search,
export as CSV, erase) behind an admin-only BFF route.
