Two kinds of pattern. A **use-case pattern** (P-n) is the shape of one use case: a use case
names the pattern(s) it follows and describes only what is specific to it. A **cross-cutting
pattern** (X-n) is what every use case runs inside (tracing, audit, login, retention,
configuration): use cases don't name them; the foundation stories build them once.

Participants are the layers from the project's `overview.md`; the same names are enforced by the
layering check. Mapping and errors follow P-ADR-006: mapping happens at the interface where the
representation changes (consumer ↔ api, repository ↔ database, integrations ↔ external system),
and each layer raises only its own errors. The notes under each diagram show the error path.

Each pattern is generic; the **binding** under it says how this stack builds it and names the
**reference implementation** to copy. A binding marked *draft* has none yet: the project's first
story that builds the pattern becomes the reference, and is promoted into the library.
