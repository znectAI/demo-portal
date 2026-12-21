Status: ready

Use case: none
Criteria: none
Pattern: none
Spec impact: none

## Summary
`devtools/requirement_report.py` currently captures the requirement text only on a
test's call-phase report, so the "Requirement" cell is empty for a skipped test or a
set-up failure — exactly the rows a reader most needs to tie to a requirement. Record
that text on every phase's report (set-up, call, teardown) and render it in the row's
cell whatever the phase.

## Interfaces
Unchanged contracts, restated precisely because tests are written against them:
- `devtools.requirement_report._requirements_text(item: pytest.Item) -> str` — unchanged.
  Flattens, in order, every positional argument of every `req` marker
  (`item.iter_markers("req")`, `marker.args`), joins them with `", "`, and HTML-escapes
  with `html.escape`; returns exactly `"-"` when the item names no id. No deduplication.
- `devtools.requirement_report.pytest_runtest_makereport(item, call)` — a hookwrapper.
  After `outcome = yield`, it now sets `report.requirements_text = _requirements_text(item)`
  on the report of **every** phase (`report.when` in `("setup", "call", "teardown")`),
  not only `call`. A `pass` report (e.g. a passed setup) still carries the attribute; only
  non-passed setup/teardown reports and the call report become table rows, so the attribute
  is only visible on rows that render.
- `devtools.requirement_report.pytest_html_results_table_row(report, cells)` — appends one
  cell `<td>{text}</td>` for **every** phase's report, where
  `text = getattr(report, "requirements_text", "-")`. There is no longer a `when == "call"`
  branch that wrote `""` for setup/teardown.
- Report contract (what the new tests assert on the generated `report.html`, via the existing
  `_cells_by_function` helper, which reads each nodeid's first JSON row — the set-up/error row
  for the cases below): a test's set-up row shows the escaped, comma-joined ids under the
  `Requirement` header, or `-` when it names none. The ids stay HTML-escaped and
  comma-separated exactly as today.

## Files to change
- `devtools/requirement_report.py` — drop the `if report.when == "call":` guard in
  `pytest_runtest_makereport` so every phase's report stores `requirements_text`; replace the
  conditional in `pytest_html_results_table_row` with `getattr(report, "requirements_text", "-")`;
  update the two docstrings that say "call-phase".
- `tests/test_requirement_report.py` — add a second subprocess-style case file and fixture and
  three tests, each citing `P-ADR-005`. The existing tests and fixtures are left untouched.

## Size
Files: 2 (1 source, 1 test)
Diff lines: ~60 added and changed (source ~6 lines; tests ~55 lines — one case file constant,
one module fixture, three test functions)

## Steps
```yaml
- id: S1
  title: Render the requirement on every phase
  depends_on: []
  files: [devtools/requirement_report.py]
  done_when: >
    The existing tests/test_requirement_report.py still pass, and the three new tests (added in
    the same change, written against the interfaces above) pass: a skipped test naming UC-001.AC1
    shows UC-001.AC1 in its Requirement cell, a test naming UC-002.AC1 whose fixture raises shows
    UC-002.AC1 in its set-up row, and a skipped test with no req marker shows a dash.
```

## Acceptance criteria
1. A test marked `@pytest.mark.skip` that names `UC-001.AC1` shows `UC-001.AC1` in its row's
   Requirement cell.
2. A test that names `UC-002.AC1` and whose fixture raises shows `UC-002.AC1` in the row of its
   set-up error.
3. A skipped test with no `req` marker shows `-`.
4. The existing behaviour is unchanged: ids stay HTML-escaped and comma-separated, a marker-less
   passing test shows `-`, and the existing tests in the file pass.

## Test plan
- **AC1** — `tests/test_requirement_report.py::test_skipped_test_shows_its_requirement`
  (`@pytest.mark.req("P-ADR-005")`): run pytest in a subprocess on a temp file holding a
  `@pytest.mark.skip` test marked `@pytest.mark.req("UC-001.AC1")`; assert its Requirement cell is
  `UC-001.AC1`.
- **AC2** — `tests/test_requirement_report.py::test_setup_error_shows_its_requirement`
  (`@pytest.mark.req("P-ADR-005")`): same run; a test marked `@pytest.mark.req("UC-002.AC1")`
  whose fixture raises; assert its set-up (first) row's Requirement cell is `UC-002.AC1`.
- **AC3** — `tests/test_requirement_report.py::test_skipped_test_without_marker_shows_dash`
  (`@pytest.mark.req("P-ADR-005")`): same run; a `@pytest.mark.skip` test with no `req` marker;
  assert its Requirement cell is `-`.
- **AC4** — the existing `test_ac2_requirement_column_lists_each_tests_ids`,
  `test_ac3_angle_bracket_id_is_escaped`, and the other untouched tests still pass.

## Risks and assumptions
- The new case file is run in its own subprocess (a separate fixture), not added to the existing
  shared `_CASES`/`report_html` run, because its fixture-error test makes that run exit non-zero
  and the existing tests assert `returncode == 0`. The report is still written on an erroring run
  (pytest-html generates it in `pytest_sessionfinish` regardless of outcome).
- In pytest-html 4 the JSON blob keys rows by the plain `nodeid`, and a skipped or setup-errored
  test's first (and only) row is its `::setup` row, so the existing `_cells_by_function` helper —
  which reads `rows[0]` — resolves each nodeid to the correct cell without change.
- A collect-phase report (a collection error) has no `item` and no `requirements_text`, so the row
  hook's `getattr` fallback now renders `-` for it instead of the previous `""`. This is a one-cell
  cosmetic change on collection-error rows only, and is consistent with "no requirement named";
  it is not part of the story's acceptance criteria.
- No spec, CI, `.importlinter`, or application change: `devtools/` and `tests/` sit outside the
  `app` package, so the layering contracts are unaffected; `Spec impact: none`.

Status chosen: ready.