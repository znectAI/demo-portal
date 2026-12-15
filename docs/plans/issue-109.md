Status: ready

Use case: none
Criteria: none
Pattern: none
Spec impact: none

## Summary
Bump the dev-only `jinja2` pin in `requirements-dev.txt` from `3.1.5` to `3.1.6` to clear
CVE-2025-27516, and add one test in `tests/test_requirement_report.py` (tagged `P-ADR-005`, like
its neighbours) that the pinned version is 3.1.6 or later, compared as version numbers.

## Interfaces
- `requirements-dev.txt`, line `jinja2==3.1.5` (in its present alphabetical place, after
  `iniconfig` and before `jsonschema`) becomes `jinja2==3.1.6`. The `# via pytest-html` comment
  on the following line and every other line stay unchanged.
- New helper in `tests/test_requirement_report.py`:
  `_pinned_version(text: str, name: str) -> str` — returns the version string for the
  `name==version` line in `text` (the `==`-joined pin), by splitting the line on the first `==`;
  raises `AssertionError` (with the name in the message) when no such line exists.
- New test in `tests/test_requirement_report.py`:
  `test_jinja2_dev_pin_is_3_1_6_or_later() -> None`, marked
  `@pytest.mark.req("P-ADR-005")`. It reads `_REQUIREMENTS_DEV_TXT.read_text()`, extracts the pin
  with `_pinned_version(text, "jinja2")`, and asserts with `packaging.version.Version` that the
  extracted version is `>= packaging.version.Version("3.1.6")`. `packaging` is already pinned in
  `requirements-dev.txt` (via pytest), so no dependency is added.

## Files to change
- `requirements-dev.txt` — change `jinja2==3.1.5` to `jinja2==3.1.6`; nothing else.
- `tests/test_requirement_report.py` — add the `_pinned_version` helper and the
  `test_jinja2_dev_pin_is_3_1_6_or_later` test described above. Existing tests are untouched.

## Size
Files: 2 (1 pin, 1 test)
Diff lines: ~15 added and changed (1 pin line, ~14 lines of helper + test)

## Steps
```yaml
- id: S1
  title: Move the dev jinja2 pin to 3.1.6 and add the guard test
  depends_on: []
  files: [requirements-dev.txt]
  done_when: >
    requirements-dev.txt pins jinja2==3.1.6, and the new
    tests/test_requirement_report.py::test_jinja2_dev_pin_is_3_1_6_or_later test (written
    against _pinned_version and packaging.version.Version above) passes, together with the
    existing tests in that file.
```

## Acceptance criteria
1. `requirements-dev.txt` pins `jinja2==3.1.6`; no other file and no other pin in that file
   changes (only the `==3.1.5` text becomes `==3.1.6`).
2. `tests/test_requirement_report.py` has one new test, tagged `P-ADR-005`, that reads the pinned
   `jinja2` version from `requirements-dev.txt` and asserts it is 3.1.6 or later using a numeric
   version comparison, never a string/text comparison.

## Test plan
- **AC1** — `test_jinja2_dev_pin_is_3_1_6_or_later` reads the pin directly (so it fails on any
  other value), and the story's one-line diff is the only change outside the test file. The
  existing `test_ac1_pytest_html_is_a_dev_only_dependency` keeps guarding that `jinja2` stays a
  dev-only pin in its alphabetical place.
- **AC2** — `test_jinja2_dev_pin_is_3_1_6_or_later`: `_pinned_version(text, "jinja2")` then
  `packaging.version.Version(pinned) >= packaging.version.Version("3.1.6")`, so `3.1.10` would
  pass while `3.1.5` and a lexicographic string comparison would not.

## Risks and assumptions
- `jinja2` is a transitive pin of `pytest-html` (the `# via pytest-html` comment), so
  `requirements-dev.in` lists none of it and is not touched; the pin is bumped in place without
  regenerating the lock file. 3.1.5 → 3.1.6 is a patch release and satisfies pytest-html's
  unpinned `jinja2` requirement.
- `markupsafe==3.0.4` (already present) satisfies jinja2 3.1.x's `MarkupSafe>=2.0`, so no other
  pin moves.
- The alphabetical-order assertion in the existing test observes package names only, so a version
  bump leaves it green.
- This is a development-only dependency (used solely by the #107 report); no application,
  spec, CI, or other dependency changes.

Status chosen: ready.