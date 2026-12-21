"""The opt-in HTML requirement report (issue #107).

This story is a development tool with no use case of its own (see the plan's Status
header: "Use case: none, Criteria: none"). Its ``req`` ids therefore cite the decisions
the work attaches to, mirroring ``tests/test_issue_94_spec.py``:

- ``P-ADR-001`` — the report renders the traceability ("which requirement each test
  proves") that P-ADR-001 makes machine-checkable;
- ``P-ADR-005`` — the pinned ``pytest-html`` dev dependency extends the pytest dev
  stack P-ADR-005 names.

Each test runs pytest in a subprocess on a small test file written to a temporary
folder, exactly as the plan's "Report contract" prescribes, and asserts on the
generated ``report.html``.
"""

import importlib
import json
import re
import subprocess
import sys
from html import unescape
from html.parser import HTMLParser
from pathlib import Path

import pytest
from packaging.version import Version

_ROOT = Path(__file__).resolve().parent.parent
_REQUIREMENTS_DEV_IN = _ROOT / "requirements-dev.in"
_REQUIREMENTS_DEV_TXT = _ROOT / "requirements-dev.txt"
_REQUIREMENTS_IN = _ROOT / "requirements.in"
_REQUIREMENTS_TXT = _ROOT / "requirements.txt"
_GITIGNORE = _ROOT / ".gitignore"
_README = _ROOT / "README.md"

_REPORT_COMMAND = (
    "python -m pytest -p devtools.requirement_report --html=report.html --self-contained-html"
)

# A small stand-in for a real test file: one id, two ids, none, and an id carrying "<".
_CASES = """\
import pytest


@pytest.mark.req("UC-004.AC3")
def test_one_req():
    pass


@pytest.mark.req("UC-004.AC3", "UC-004.AC4")
def test_two_reqs():
    pass


def test_no_req():
    pass


# Through a variable: the spec checker reads literal ids as citations, and this is not one.
ESCAPING_ID = "req<1"


@pytest.mark.req(ESCAPING_ID)
def test_escaping():
    pass
"""

# A second stand-in: a skipped test naming an id, a test whose fixture raises, and a
# skipped test naming no id. Run in its own subprocess (its own fixture) because the
# fixture error makes this run exit non-zero, while the existing tests assert
# ``returncode == 0`` on the shared ``_CASES`` run.
_ERROR_CASES = """\
import pytest


@pytest.mark.skip(reason="not implemented")
@pytest.mark.req("UC-001.AC1")
def test_skipped_with_req():
    pass


@pytest.fixture
def broken_fixture():
    raise RuntimeError("boom")


@pytest.mark.req("UC-002.AC1")
def test_setup_error(broken_fixture):
    pass


@pytest.mark.skip(reason="not implemented")
def test_skipped_no_req():
    pass
"""


class _TablesParser(HTMLParser):
    """Collect each ``<table>``'s rows of cell texts, ignoring nested markup."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tables: list[list[list[str]]] = []
        self._table: list[list[str]] | None = None
        self._row: list[str] | None = None
        self._cell: list[str] | None = None

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag == "table":
            self._table = []
            self.tables.append(self._table)
        elif self._table is not None and tag == "tr":
            self._row = []
            self._table.append(self._row)
        elif self._row is not None and tag in ("th", "td"):
            self._cell = []

    def handle_endtag(self, tag: str) -> None:
        if tag in ("th", "td") and self._cell is not None:
            self._row.append("".join(self._cell).strip())
            self._cell = None

    def handle_data(self, data: str) -> None:
        if self._cell is not None:
            self._cell.append(data)


def _run_pytest(args: list[str], cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", "pytest", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=120,
    )


def _tables(html_text: str) -> list[list[list[str]]]:
    parser = _TablesParser()
    parser.feed(html_text)
    return parser.tables


def _results_table(tables: list[list[list[str]]]):
    for table in tables:
        for header_idx, row in enumerate(table):
            if "Result" in row and "Test" in row:
                return table, header_idx
    return None, None


def _requirement_header(html_text: str) -> list[str]:
    """The header cells of the results table (empty when there is no results table)."""
    table, header_idx = _results_table(_tables(html_text))
    return table[header_idx] if table is not None else []


def _json_blob(html_text: str) -> dict:
    """The report's result rows: ``pytest-html`` 4 keeps them as JSON in the
    ``data-jsonblob`` attribute, and its bundled script builds the table in the browser."""
    match = re.search(r'data-jsonblob="([^"]*)"', html_text)
    assert match, "report has no data-jsonblob attribute"
    return json.loads(unescape(match.group(1)))


def _cells_by_function(html_text: str) -> dict[str, str]:
    """Map each result row's test function name to its Requirement cell's HTML.

    The header row is in the page, and locates the column; the cells are in the JSON.
    """
    header = _requirement_header(html_text)
    if "Requirement" not in header:
        return {}
    req_idx = header.index("Requirement")
    cells = {}
    for nodeid, rows in _json_blob(html_text)["tests"].items():
        cell = re.search(r"<td[^>]*>(.*?)</td>", rows[0]["resultsTableRow"][req_idx])
        assert cell, f"the Requirement cell for {nodeid} is not a <td>"
        cells[nodeid.rsplit("::", 1)[-1]] = cell.group(1)
    return cells


def _package_names(text: str) -> list[str]:
    return [
        line.split("==", 1)[0] for line in text.splitlines() if re.match(r"^[a-z0-9._-]+==", line)
    ]


def _pinned_version(text: str, name: str) -> str:
    """The version string for the ``name==version`` pin in ``text``.

    Splits the matching line on its first ``==``; raises ``AssertionError`` (naming
    ``name``) when no ``name==version`` line exists.
    """
    for line in text.splitlines():
        if line.startswith(name + "=="):
            return line.split("==", 1)[1]
    raise AssertionError(f"{name} has no == pin in the requirements file")


def _require_report_plugin() -> None:
    """Fail with the plugin's ``ImportError`` until ``devtools.requirement_report`` exists.

    The report column is the new behaviour under test, and every assertion in this file is
    a consequence of that module. Importing it here keeps the not-yet-built feature a clean
    ``ModuleNotFoundError`` rather than a subprocess/fixture error or an unrelated
    file-content assertion.
    """
    importlib.import_module("devtools.requirement_report")


@pytest.fixture(scope="module")
def temp_test_file(tmp_path_factory) -> Path:
    path = tmp_path_factory.mktemp("req-report-cases") / "test_report_cases.py"
    path.write_text(_CASES)
    return path


@pytest.fixture(scope="module")
def report_html(tmp_path_factory, temp_test_file: Path) -> tuple[Path, subprocess.CompletedProcess]:
    """Run pytest once with the plugin; return ``(report.html, subprocess result)``.

    The return code is asserted by each test — after it has confirmed the plugin exists —
    so a missing plugin surfaces as the plugin's ``ImportError``, not as a fixture error.
    """
    out = tmp_path_factory.mktemp("req-report-out") / "report.html"
    result = _run_pytest(
        [
            "-p",
            "devtools.requirement_report",
            f"--html={out}",
            "--self-contained-html",
            str(temp_test_file),
        ],
        cwd=_ROOT,
    )
    return out, result


@pytest.fixture(scope="module")
def error_test_file(tmp_path_factory) -> Path:
    path = tmp_path_factory.mktemp("req-report-error-cases") / "test_report_error_cases.py"
    path.write_text(_ERROR_CASES)
    return path


@pytest.fixture(scope="module")
def error_report_html(
    tmp_path_factory, error_test_file: Path
) -> tuple[Path, subprocess.CompletedProcess]:
    """Run pytest once on the error/skip case file; return ``(report.html, result)``.

    This run exits non-zero (the fixture error), so it is kept separate from the
    shared ``report_html`` run whose tests assert ``returncode == 0``. The report is
    still written: pytest-html generates it in ``pytest_sessionfinish`` regardless of
    outcome.
    """
    out = tmp_path_factory.mktemp("req-report-error-out") / "report.html"
    result = _run_pytest(
        [
            "-p",
            "devtools.requirement_report",
            f"--html={out}",
            "--self-contained-html",
            str(error_test_file),
        ],
        cwd=_ROOT,
    )
    return out, result


@pytest.mark.req("P-ADR-005")
def test_ac1_pytest_html_is_a_dev_only_dependency() -> None:
    """AC1: the three report pins live in the dev requirements, not the app's."""
    _require_report_plugin()
    assert "pytest-html" in _REQUIREMENTS_DEV_IN.read_text().splitlines()

    names = _package_names(_REQUIREMENTS_DEV_TXT.read_text())
    assert "jinja2" in names
    assert "pytest-html" in names
    assert "pytest-metadata" in names
    # Alphabetical place, per the plan.
    assert names.index("iniconfig") < names.index("jinja2") < names.index("jsonschema")
    assert (
        names.index("pytest")
        < names.index("pytest-html")
        < names.index("pytest-metadata")
        < names.index("python-dotenv")
    )

    for name in ("pytest-html", "jinja2", "pytest-metadata"):
        assert name not in _REQUIREMENTS_IN.read_text().splitlines()
        assert name not in _package_names(_REQUIREMENTS_TXT.read_text())


@pytest.mark.req("P-ADR-005")
def test_ac1_dev_dependencies_import() -> None:
    """AC1: the pins resolve — ``pytest_html``, ``jinja2`` and ``pytest_metadata`` import."""
    _require_report_plugin()
    for module in ("pytest_html", "jinja2", "pytest_metadata"):
        assert importlib.import_module(module) is not None


@pytest.mark.req("P-ADR-001")
def test_ac2_requirement_column_lists_each_tests_ids(
    report_html: tuple[Path, subprocess.CompletedProcess],
) -> None:
    """AC2: one id, two comma-separated ids, and a dash for a marker-less test."""
    _require_report_plugin()
    out, result = report_html
    assert result.returncode == 0, result.stdout + result.stderr
    source = out.read_text()
    cells = _cells_by_function(source)
    assert cells["test_one_req"] == "UC-004.AC3"
    assert cells["test_two_reqs"] == "UC-004.AC3, UC-004.AC4"
    assert cells["test_no_req"] == "-"
    assert "Requirement" in _requirement_header(source)


@pytest.mark.req("P-ADR-001")
def test_ac3_angle_bracket_id_is_escaped(
    report_html: tuple[Path, subprocess.CompletedProcess],
) -> None:
    """AC3: an id containing ``<`` appears as ``&lt;``, never as a raw ``<``."""
    _require_report_plugin()
    out, result = report_html
    assert result.returncode == 0, result.stdout + result.stderr
    escaped = _cells_by_function(out.read_text())["test_escaping"]
    assert escaped == "req&lt;1"
    assert "<" not in escaped


@pytest.mark.req("P-ADR-001")
def test_ac4_html_without_plugin_has_no_requirement_column(
    temp_test_file: Path, tmp_path: Path
) -> None:
    """AC4: ``--html`` without ``-p devtools.requirement_report`` adds no column."""
    _require_report_plugin()
    out = tmp_path / "report-no-plugin.html"
    result = _run_pytest(
        [f"--html={out}", "--self-contained-html", str(temp_test_file)],
        cwd=_ROOT,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert out.exists()
    header = _requirement_header(out.read_text())
    assert header, "no results table found in the report"
    assert "Requirement" not in header


@pytest.mark.req("P-ADR-001")
def test_ac4_plain_pytest_writes_no_report_file(temp_test_file: Path, tmp_path: Path) -> None:
    """AC4: a plain ``pytest -q`` run writes no ``report.html``."""
    cwd = tmp_path / "plain-run"
    cwd.mkdir()
    result = _run_pytest(["-q", str(temp_test_file)], cwd=cwd)
    assert result.returncode == 0, result.stdout + result.stderr
    assert not (cwd / "report.html").exists()


@pytest.mark.req("P-ADR-001")
def test_ac5_report_is_gitignored_and_documented() -> None:
    """AC5: ``report.html`` is ignored and README documents the report command."""
    _require_report_plugin()
    assert "report.html" in _GITIGNORE.read_text().splitlines()
    assert _REPORT_COMMAND in _README.read_text()


@pytest.mark.req("P-ADR-005")
def test_jinja2_dev_pin_is_3_1_6_or_later() -> None:
    """AC1/AC2: the dev ``jinja2`` pin is 3.1.6 or later, compared numerically.

    There is no importable symbol for a version bump, so the not-yet-bumped pin is
    this assertion — it names the missing behaviour, rather than a bare comparison
    or the report-plugin guard (which is this file's #107 feature, already built).
    """
    pinned = _pinned_version(_REQUIREMENTS_DEV_TXT.read_text(), "jinja2")
    assert Version(pinned) >= Version("3.1.6"), (
        f"jinja2 dev pin must be 3.1.6 or later to close CVE-2025-27516, "
        f"but it is pinned at {pinned}"
    )


@pytest.mark.req("P-ADR-005")
def test_skipped_test_shows_its_requirement(
    error_report_html: tuple[Path, subprocess.CompletedProcess],
) -> None:
    """AC1: a test marked ``skip`` that names ``UC-001.AC1`` shows it in its
    Requirement cell.

    There is no importable symbol for the per-phase rendering, so the empty cell is
    this assertion — it names the missing behaviour, rather than the report-plugin
    guard (which is this file's #107 feature, already built).
    """
    out, result = error_report_html
    assert result.returncode != 0, result.stdout + result.stderr
    cells = _cells_by_function(out.read_text())
    assert cells["test_skipped_with_req"] == "UC-001.AC1", (
        "a skipped test's Requirement cell must show its req id, "
        f"but it is {cells['test_skipped_with_req']!r}"
    )


@pytest.mark.req("P-ADR-005")
def test_setup_error_shows_its_requirement(
    error_report_html: tuple[Path, subprocess.CompletedProcess],
) -> None:
    """AC2: a test that names ``UC-002.AC1`` whose fixture raises shows it in its
    set-up (first) row's Requirement cell.

    There is no importable symbol for the per-phase rendering, so the empty cell is
    this assertion — it names the missing behaviour, rather than the report-plugin
    guard (which is this file's #107 feature, already built).
    """
    out, result = error_report_html
    assert result.returncode != 0, result.stdout + result.stderr
    cells = _cells_by_function(out.read_text())
    assert cells["test_setup_error"] == "UC-002.AC1", (
        "a set-up error's Requirement cell must show its req id, "
        f"but it is {cells['test_setup_error']!r}"
    )


@pytest.mark.req("P-ADR-005")
def test_skipped_test_without_marker_shows_dash(
    error_report_html: tuple[Path, subprocess.CompletedProcess],
) -> None:
    """AC3: a skipped test with no ``req`` marker shows ``-`` in its Requirement cell.

    There is no importable symbol for the per-phase rendering, so the empty cell is
    this assertion — it names the missing behaviour, rather than the report-plugin
    guard (which is this file's #107 feature, already built).
    """
    out, result = error_report_html
    assert result.returncode != 0, result.stdout + result.stderr
    cells = _cells_by_function(out.read_text())
    assert cells["test_skipped_no_req"] == "-", (
        "a skipped test with no req marker must show a dash in its Requirement cell, "
        f"but it is {cells['test_skipped_no_req']!r}"
    )
