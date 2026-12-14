# Baselines

Every signed-off version of this project's specs, by layer and newest first, written by the znectAI
orchestrator. A baseline is a tag that never moves. Each layer has its own counter; "Built from"
says what it was made from. Rows are never removed: an old baseline is marked superseded.

| Baseline | Date | Built from | Changes | Signed off | Status |
|---|---|---|---|---|---|
| requirements-v1 | — | recorded before the manifest | — | — | current |
| use-cases-v5 | 2026-12-02 | requirements-v1 + C-1..C-4 | CR-2 | Ravi (business owner), by hand on merge (no gate run) | current |
| use-cases-v4 | 2026-11-30 | requirements-v1 + C-1..C-4 | CR-1 | Ravi (business owner), gate 1 | superseded by use-cases-v5 |
| use-cases-v3 | 2026-11-28 | requirements-v1 + C-1..C-4 | — | Ravi (business owner), gate 1 | superseded by use-cases-v4 |
| use-cases-v2 | — | recorded before the manifest | — | — | superseded by use-cases-v3 |
| use-cases-v1 | — | recorded before the manifest | — | — | superseded by use-cases-v2 |
| design-v4 | 2026-12-14 | use-cases-v5 | CR-6 | znectAI architect (technical reviewer (znectAI)), gate 2 | current |
| design-v3 | 2026-12-10 | use-cases-v5 | CR-4 | Ravi (business owner), by hand on merge (no gate run) | superseded by design-v4 |
| design-v2 | 2026-12-02 | use-cases-v5 | CR-2 | Ravi (business owner), by hand on merge (no gate run) | superseded by design-v3 |
| design-v1 | 2026-12-01 | use-cases-v4 | — | znectAI architect (technical reviewer (znectAI)), gate 2 | superseded by design-v2 |
| plan-v4 | 2026-12-14 | plan-v3 + design-v4 | CR-6 | znectAI architect (technical reviewer (znectAI)), gate 2, with design-v4 | current |
| plan-v3 | 2026-12-12 | design-v3 | adds S-027 (scheduler process) | Ravi (business owner), by hand on merge (no gate run) | superseded by plan-v4 |
| plan-v2 | 2026-12-07 | design-v2 | — | Ravi (business owner), by hand on merge (no gate run) | superseded by plan-v3 |
| plan-v1 | 2026-12-03 | design-v2 | — | Ravi (business owner), gate 3 | superseded by plan-v2 |
