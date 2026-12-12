"""Privacy-request view-model mappings (S-023, S3) — EX-WEB-18/19/20 byte-for-byte.

Covers the three ``app.mapping.web_ui`` functions the plan adds: ``to_privacy_search_view``
(EX-WEB-18), ``to_privacy_export`` (EX-WEB-19) and ``to_privacy_delete_result_view``
(EX-WEB-20). The generic runner (``tests/test_consumer_examples.py``) skips the examples
these dedicated tests cite, so each test reproduces the spec's example input/output
verbatim plus the edge cases the examples do not pin (the empty-search shape and the
reminder-choice labels).
"""

from datetime import UTC, datetime

import pytest

from app.mapping.web_ui import (
    to_privacy_delete_result_view,
    to_privacy_export,
    to_privacy_search_view,
)

_DELETE_BLOCKED_MESSAGE = (
    "This customer has an upcoming appointment. Cancel it in Google Calendar first, then delete."
)


@pytest.mark.req("EX-WEB-18")
def test_ex_web_18_search_view_byte_for_byte():
    assert to_privacy_search_view(
        email="Customer@Example.com",
        now="2026-11-28T09:00:00Z",
        timezone="America/New_York",
        appointments=[
            {
                "reference": "APT-0007",
                "start_time": "2026-12-01T14:00:00Z",
                "status": "Booked",
                "customer_name": "A. Customer",
                "customer_email": "customer@example.com",
                "customer_phone": "01234 567890",
                "note": "",
            },
            {
                "reference": "APT-0003",
                "start_time": "2026-11-04T16:00:00Z",
                "status": "Cancelled",
                "customer_name": "A. Customer",
                "customer_email": "customer@example.com",
                "customer_phone": None,
                "note": "Back pain",
            },
        ],
    ) == {
        "email": "customer@example.com",
        "count": 2,
        "appointments": [
            {
                "reference": "APT-0007",
                "dateTime": "Tuesday 1 December, 09:00",
                "status": "Booked",
                "upcoming": True,
                "name": "A. Customer",
                "phone": "01234 567890",
                "note": "",
            },
            {
                "reference": "APT-0003",
                "dateTime": "Wednesday 4 November, 11:00",
                "status": "Cancelled",
                "upcoming": False,
                "name": "A. Customer",
                "phone": "",
                "note": "Back pain",
            },
        ],
        "canDelete": False,
        "deleteBlockedReason": _DELETE_BLOCKED_MESSAGE,
    }


@pytest.mark.req("EX-WEB-18")
def test_ex_web_18_empty_search_keeps_the_shape():
    assert to_privacy_search_view(
        email="Customer@Example.com",
        now="2026-11-28T09:00:00Z",
        timezone="America/New_York",
        appointments=[],
    ) == {
        "email": "customer@example.com",
        "count": 0,
        "appointments": [],
        "canDelete": True,
        "deleteBlockedReason": None,
    }


@pytest.mark.req("EX-WEB-19")
def test_ex_web_19_export_byte_for_byte():
    assert to_privacy_export(
        timezone="America/New_York",
        appointments=[
            {
                "reference": "APT-0007",
                "start_time": "2026-12-01T14:00:00Z",
                "status": "Booked",
                "customer_name": "A. Customer",
                "customer_email": "customer@example.com",
                "customer_phone": "01234 567890",
                "note": "",
                "reminder_choice": "15_min",
                "created_at": "2026-11-27T15:12:00Z",
            },
        ],
    ) == {
        "fileName": "customer-data.csv",
        "header": [
            "reference",
            "date_time",
            "status",
            "name",
            "email",
            "phone",
            "note",
            "reminder",
            "created",
        ],
        "rows": [
            [
                "APT-0007",
                "2026-12-01 09:00",
                "Booked",
                "A. Customer",
                "customer@example.com",
                "01234 567890",
                "",
                "15 minutes before",
                "2026-11-27 10:12",
            ],
        ],
    }


@pytest.mark.req("EX-WEB-19")
@pytest.mark.parametrize(
    ("reminder_choice", "label"),
    [
        ("15_min", "15 minutes before"),
        ("1_hour", "1 hour before"),
        ("24_hours", "24 hours before"),
        ("none", "No reminder"),
    ],
)
def test_ex_web_19_reminder_labels(reminder_choice, label):
    view = to_privacy_export(
        timezone="UTC",
        appointments=[
            {
                "reference": "APT-0001",
                "start_time": datetime(2026, 12, 1, 14, 0, tzinfo=UTC),
                "status": "Booked",
                "customer_name": "A. Customer",
                "customer_email": "customer@example.com",
                "customer_phone": None,
                "note": None,
                "reminder_choice": reminder_choice,
                "created_at": datetime(2026, 11, 27, 15, 12, tzinfo=UTC),
            },
        ],
    )

    assert view["rows"][0][7] == label


@pytest.mark.req("EX-WEB-20")
def test_ex_web_20_delete_result_view_byte_for_byte():
    assert to_privacy_delete_result_view(
        email="customer@example.com",
        anonymised_count=3,
        email_log_deleted=4,
    ) == {
        "notice": (
            "Deleted the personal details on 3 appointments and 4 sent-email records "
            "for customer@example.com."
        )
    }
