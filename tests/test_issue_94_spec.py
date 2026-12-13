"""Spec conformance for issue #94's S1 deliverables (look only, no backend change).

The story's first step writes three spec files — ``specs/architecture/decisions/
ADR-005-booking-screens-ui-kit.md``, the P1–P4 wireframes + accessibility notes in
``specs/architecture/screens.md`` and the "visual style" line in ``specs/architecture/
consumers/web-ui.md``. These tests read those files (never a duplicate of them), so a
spec change that drops a promise this story makes is a failing test until the spec
catches up. They also pin the "no new dependency" constraint against ``web/package.json``.

The ``req`` ids cite the decisions/requirements the plan's acceptance criteria attach to
(issue #94 has no use case of its own — see the plan's Status header).
"""

import json
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parent.parent
_ADR_005 = _ROOT / "specs" / "architecture" / "decisions" / "ADR-005-booking-screens-ui-kit.md"
_SCREENS = _ROOT / "specs" / "architecture" / "screens.md"
_WEB_UI = _ROOT / "specs" / "architecture" / "consumers" / "web-ui.md"
_PACKAGE_JSON = _ROOT / "web" / "package.json"

# The dependency names the app ships with today. Adding any dependency to the web client
# is forbidden by issue #94 ("No new dependencies"), so the exact set must not change.
_DEPENDENCIES = {
    "@emotion/react",
    "@emotion/styled",
    "@mui/material",
    "react",
    "react-dom",
    "react-router-dom",
}
_DEV_DEPENDENCIES = {
    "@eslint/js",
    "@testing-library/dom",
    "@testing-library/jest-dom",
    "@testing-library/react",
    "@testing-library/user-event",
    "@types/jest-axe",
    "@types/node",
    "@types/react",
    "@types/react-dom",
    "@vitejs/plugin-react",
    "eslint",
    "eslint-plugin-jsx-a11y",
    "eslint-plugin-react",
    "eslint-plugin-react-hooks",
    "globals",
    "jest-axe",
    "jsdom",
    "typescript",
    "typescript-eslint",
    "vite",
    "vitest",
}


def _text(path: Path) -> str:
    return path.read_text()


@pytest.mark.req("ADR-005")
def test_ac7_no_new_dependency():
    """The web client keeps exactly the shipped dependency set (look-only change)."""
    package = json.loads(_text(_PACKAGE_JSON))
    assert set(package["dependencies"]) == _DEPENDENCIES
    assert set(package["devDependencies"]) == _DEV_DEPENDENCIES


@pytest.mark.req("ADR-005", "P-ADR-008")
def test_ac3_header_band_and_steps_in_wireframes():
    """screens.md adds the header band (title + Time/Details/Confirm) to P1–P4."""
    wireframes = _text(_SCREENS)
    assert "Header band" in wireframes
    assert "Step indicator" in wireframes or "Time" in wireframes
    for label in ("Time", "Details", "Confirm"):
        assert label in wireframes
    # Every booking screen, P1 to P4, carries the shared band.
    for screen in ("P1 Pick a time", "P2 Your details", "P3 Check and confirm", "P4 Booked"):
        assert screen in wireframes


@pytest.mark.req("ADR-005")
def test_ac5_fonts_are_fallback_stacks_only():
    """ADR-005 fixes Georgia / system sans-serif and forbids web fonts / off-site loads."""
    adr = _text(_ADR_005)
    assert "No web fonts" in adr
    assert "Georgia" in adr
    assert "system sans-serif" in adr or "system sans" in adr
    assert "nothing loaded from another site" in adr


@pytest.mark.req("ADR-005")
def test_ac7_header_band_holds_only_title_and_steps():
    """ADR-005 forbids business name / phone / logo in the header band."""
    adr = _text(_ADR_005)
    assert "no business name, phone or" in adr
    assert "no new dependencies" in adr.lower() or "No new dependencies" in adr
    assert "no backend, API, data-model or message changes" in adr


@pytest.mark.req("ADR-005", "NFR-6")
def test_ac1_calendar_day_key_uses_label_and_start_only():
    """The calendar asks for no new field: day cells come from ``date`` + first ``start``."""
    adr = _text(_ADR_005)
    assert "no new field" in adr
    assert "first slot" in adr
    assert "1 January" in adr


@pytest.mark.req("NFR-6")
def test_ac2_keyboard_and_dot_never_the_only_sign():
    """screens.md accessibility notes pin keyboard use and the not-only-dot rule."""
    screens = _text(_SCREENS)
    assert "keyboard" in screens
    assert "never the only sign" in screens


@pytest.mark.req("NFR-6")
def test_ac9_360px_44px_and_wcag_in_wireframes_accessibility():
    """NFR-6 still holds: 360 px, 44 px targets and WCAG 2.1 AA stay in the notes."""
    screens = _text(_SCREENS)
    assert "360 px" in screens
    assert "44" in screens and "px" in screens
    assert "WCAG 2.1 AA" in screens


@pytest.mark.req("ADR-005")
def test_consumers_web_ui_points_at_adr_005():
    """consumers/web-ui.md's visual-style line no longer says style is unspecified."""
    web_ui = _text(_WEB_UI)
    assert "ADR-005" in web_ui
    assert "docs/ui-kit/booking.css" in web_ui
