"""Opt-in pytest plugin: add a "Requirement" column to a ``pytest-html`` report.

Load it only when asked for it::

    python -m pytest -p devtools.requirement_report --html=report.html \\
        --self-contained-html

The results table then shows, per test, the ids named by that test's
``@pytest.mark.req(...)`` markers (comma-separated, HTML-escaped, or ``-`` when
there are none). A plain ``pytest`` run is unchanged and writes no report file.
"""

import html

import pytest


def pytest_configure(config: pytest.Config) -> None:
    """Register the ``req`` marker so the plugin works in a self-contained
    subprocess run where ``pyproject.toml`` is not discovered."""
    config.addinivalue_line(
        "markers",
        "req(id): the requirement id(s) this test proves",
    )


def _requirements_text(item: pytest.Item) -> str:
    """The per-test cell text: every positional id of every ``req`` marker, in
    order, joined with ``", "`` and HTML-escaped; ``-`` when there are none."""
    ids = [str(arg) for marker in item.iter_markers("req") for arg in marker.args]
    if not ids:
        return "-"
    return html.escape(", ".join(ids))


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item: pytest.Item, call) -> None:
    """Capture the requirement text on the call-phase report, before
    ``pytest-html`` renders the results table."""
    outcome = yield
    report = outcome.get_result()
    if report.when == "call":
        report.requirements_text = _requirements_text(item)


def pytest_html_results_table_header(cells) -> None:
    """Append the "Requirement" header cell."""
    cells.append("<th>Requirement</th>")


def pytest_html_results_table_row(report, cells) -> None:
    """Append the requirement cell for this report's row."""
    text = getattr(report, "requirements_text", "-") if report.when == "call" else ""
    cells.append(f"<td>{text}</td>")
