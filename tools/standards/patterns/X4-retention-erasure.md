## X4 Retention and erasure

Cross-cutting: keep personal and operational data only as long as the requirements say, and
remove a person's data when they ask.

- **Rules live in the design.** Each table in `persistence.yaml` states its `retention`
  ("deleted after 90 days", "anonymised 12 months after the appointment"). Nothing else decides
  how long data is kept.
- **Retention jobs** (P7): one job per rule, daily, idempotent; it deletes or anonymises rows past
  their date in batches and logs counts. Application logs follow the logging platform's own
  retention setting, stated in the design.
- **Anonymise or delete.** Anonymise (overwrite personal fields with a fixed marker, keep ids,
  times and status) where counts or history must stay correct; delete where nothing depends on
  the row. The model says which per table.
- **Subject requests** (when the requirements have them): search by the person's identifier
  (usually email, case-insensitive) across every table that holds it; export everything found as
  a file; erase = the same anonymise/delete rules applied now, refused while the person has
  something in progress the requirements protect (an upcoming booking, an open order). Each
  search, export and erasure is audited (X2) without the person's identifier.
- **Copies outside the database** (an external calendar, the email provider, backups) are listed
  in the design with who removes them and when; backups age out on their own retention.

```mermaid
sequenceDiagram
  participant J as retention job (P7)
  participant R as repository
  participant D as database
  J->>R: rows past retention for table T (batch)
  R->>D: UPDATE personal fields to marker / DELETE
  R-->>J: count
  J->>J: log counts per table (trace per run)
```
