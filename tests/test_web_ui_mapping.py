"""``to_login_error_view`` mapping (S3) — EX-WEB-13/14/15 byte-for-byte.

Covers S-007's mapping interface: ``app.mapping.web_ui.to_login_error_view`` returns
the exact ``kind``/``message`` (and, for a lock, ``reference`` + local ``HH:MM``) from
``specs/architecture/consumers/web-ui.md``. The generic runner
(``tests/test_consumer_examples.py``) also loads these examples; these tests pin the
``timezone`` conversion and the ``reference`` = first 8 chars of the trace id directly.
"""

from datetime import UTC, datetime

import pytest
from app.mapping.web_ui import to_login_error_view

TRACE_ID = "4bf92f3577b34da6a3ce929d0e0e4736"  # pragma: allowlist secret


@pytest.mark.req("EX-WEB-13")
def test_ex_web_13_invalid():
    assert to_login_error_view("invalid") == {
        "error": {"kind": "invalid", "message": "The email, password or code is not right."}
    }


@pytest.mark.req("EX-WEB-14")
def test_ex_web_14_locked_datetime():
    assert to_login_error_view(
        "locked",
        locked_until=datetime(2026, 12, 1, 13, 35, tzinfo=UTC),
        timezone="Europe/Amsterdam",
        trace_id=TRACE_ID,
    ) == {
        "error": {
            "reference": "4bf92f35",
            "kind": "locked",
            "message": "Too many failed attempts. Try again after 14:35.",
        }
    }


@pytest.mark.req("EX-WEB-14")
def test_ex_web_14_locked_iso_string():
    assert to_login_error_view(
        "locked",
        locked_until="2026-12-01T13:35:00Z",
        timezone="Europe/Amsterdam",
        trace_id=TRACE_ID,
    ) == {
        "error": {
            "reference": "4bf92f35",
            "kind": "locked",
            "message": "Too many failed attempts. Try again after 14:35.",
        }
    }


@pytest.mark.req("EX-WEB-15")
def test_ex_web_15_session_expired():
    assert to_login_error_view("session_expired") == {
        "error": {
            "kind": "sessionExpired",
            "message": (
                "You were logged out after 8 hours without activity. Please log in again."
            ),
        }
    }
