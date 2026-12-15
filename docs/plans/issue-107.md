Status: ready

Use case: none
Criteria: none
Pattern: none
Spec impact: none

## Summary
Add an opt-in pytest plugin (`devtools/requirement_report.py`) plus the `pytest-html` dev
dependency, so a test run can produce an HTML report whose results table shows, per test, the
requirement ids named by that test's `@pytest.mark.req(...)` markers. A plain `pytest` run is
unchanged; the report is produced only when the plugin and `--html` are both given.

## Interfaces
- CLI (opt-in): `python -m pytest -p devtools.requirement_report --html=report.html --self-contained-html`
  produces `report.html` in the working directory. `python -m pytest -q` behaves as before and
  writes no report file. `--html` without `-p devtools.requirement_report` produces a report with
  no "Requirement" column.
- `devtools.requirement_report._requirements_text(item: pytest.Item) -> str` — the per-test cell
  text. It flattens, in order, every positional argument of every `req` marker on the item
  (`item.iter_markers("req")`, `marker.args`), joins them with `", "`, and HTML-escapes the result
  with `html.escape` (so `<` → `&lt;`, `&` → `&amp;`, `"` → `&quot;`). When the item has no `req`
  marker (or none carrying ids) it returns exactly `"-"`. No deduplication: ids appear exactly as
  written on the markers.
- `devtools.requirement_report.pytest_configure(config)` — registers the `req`
  (`req(id)`) marker so the plugin works in a self-contained subprocess run where `pyproject.toml`
  is not discovered. Capture of the text happens in a `pytest_runtest_makereport` hookwrapper that
  stores `_requirements_text(item)` on the call-phase report.
- `pytest_html_results_table_header(cells)` — appends one header cell with the text `Requirement`.
- `pytest_html_results_table_row(report, cells)` — appends one body cell whose content is the value
  stored on `report` (see above); a dash `-` when there are none.
- Report contract (what tests assert on the generated HTML): the results table has a header cell
  whose text is `Requirement`; each result row's cell under it contains the escaped, comma-space-joined
  ids or `-`; an id containing `<` appears as `&lt;` (never a raw `<`) in the report source.

## Files to change
Source:
- `devtools/__init__.py` — new, empty package marker.
- `devtools/requirement_report.py` — new plugin implementing the hooks and
  `_requirements_text` above.
- `requirements-dev.in` — add `pytest-html`.
- `requirements-dev.txt` — add, in alphabetical place, `jinja2==3.1.4` (after `iniconfig`,
  before `jsonschema`) with `# via pytest-html`, and `pytest-html==4.2.0` (with
  `# via -r requirements-dev.in`) plus `pytest-metadata==3.1.1` (with `# via pytest-html`),
  both after `pytest` and before `python-dotenv`. Leave `requirements.in`/`requirements.txt`
  untouched. **These three versions are starting points, not the spec:** if a security scan on
  the PR reports one of them, it moves to the fixed version and that is not a departure from this
  plan.
- `.gitignore` — add `report.html`.
- `README.md` — add a short "Test report" section with the command
  `python -m pytest -p devtools.requirement_report --html=report.html --self-contained-html`.

Tests (no step):
- `tests/test_requirement_report.py` — writes a small test file (using `@pytest.mark.req`) into a
  temporary folder and runs pytest in a subprocess (`cwd` = repo root), then asserts on the
  generated `report.html`.

## Size
Files: 7 (6 source, 1 test)
Diff lines: ~150 added and changed (plugin ~45, three pinned-package lines plus annotations, two
small doc/config edits, and ~90 lines of subprocess tests)

## Steps
```yaml
- id: S1
  title: Pin the dev-only report dependencies
  depends_on: []
  files: [requirements-dev.in, requirements-dev.txt]
  done_when: >
    Installing from requirements-dev.txt succeeds, `python -c "import pytest_html, jinja2,
    pytest_metadata"` succeeds, and the existing backend suite is green (deps only, no code
    changes yet).
- id: S2
  title: Add the requirement-report plugin and wire-up
  depends_on: [S1]
  files: [devtools/__init__.py, devtools/requirement_report.py, .gitignore, README.md]
  done_when: >
    tests/test_requirement_report.py (written against the interfaces above) passes: a single
    req id shows in the Requirement column, two ids show both, a marker-less test shows the dash,
    an id containing `<` is escaped, a run without `-p devtools.requirement_report` has no
    Requirement column, and a plain `pytest -q` writes no report file.
```

## Acceptance criteria
1. `pytest-html` (with pinned `jinja2==3.1.4` and `pytest-metadata==3.1.1`) is installed as a
   development-only dependency; `requirements.in`/`requirements.txt` are unchanged.
2. A run with `-p devtools.requirement_report --html=report.html --self-contained-html` shows a
   "Requirement" column: a test with one `req` id shows that id; a test with two ids shows both,
   comma-separated; a test with none shows a dash.
3. An id containing `<` is HTML-escaped (`&lt;`) in the report source.
4. The plugin is opt-in: a plain `pytest -q` writes no report file, and `--html` without
   `-p devtools.requirement_report` produces no "Requirement" column.
5. `report.html` is git-ignored, and `README.md` documents the report command.

## Test plan
- **AC1** — `tests/test_requirement_report.py` (or a dependency check): the pins resolve in the
  dev environment and `pytest_html`/`jinja2`/`pytest_metadata` import.
- **AC2** — subprocess tests on a temporary test file: one-`req` test, two-`req` test, and a
  marker-less test, asserting the corresponding cell values under the `Requirement` header.
- **AC3** — a temporary test whose `req` id contains `<` (e.g. `"a<b"`); the report source contains
  `&lt;` for that cell and no raw `<` in it.
- **AC4** — a subprocess `pytest -q` run asserts no `report.html` is written; a subprocess
  `--html` run without `-p devtools.requirement_report` asserts the header `Requirement` is absent.
- **AC5** — assert `report.html` is in `.gitignore` and the command appears in `README.md`.

## Risks and assumptions
- The plugin is imported with `python -m pytest` from the repo root, so `devtools` resolves via the
  current directory; the subprocess tests run with `cwd` = repo root. Because the temporary test
  file sits outside the repo, `pyproject.toml`'s `markers`/`pythonpath` are not discovered there,
  which is why the plugin registers the `req` marker itself.
- The `pytest-html` result-table hooks (`pytest_html_results_table_header`, `rows`, and the
  `pytest_runtest_makereport` capture) are used by their documented names; escaping is applied
  explicitly with the stdlib `html.escape` rather than relying on the element builder, which keeps
  the escaping behaviour pinned across `pytest-html==4.2.0`.
- No spec, CI, web-test, use-case or import-linter change is made: `devtools/` is outside the
  `app` root package, so the layering contracts are unaffected. `tools/spec_check` reads `req`
  markers from source and is unaffected by the report plugin.
- The `jinja2==3.1.4` pin is intentionally older (the story's stated exit-run checkpoint), so the
  scan gate may flag it; a moved pin to the fixed version is expected and not a plan departure.

Status chosen: ready.