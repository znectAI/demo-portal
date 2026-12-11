"""Daily-update email mapping (S2, issue-41).

Covers ``app.mapping.email_service.to_daily_update_email``: the owner's address,
the ``Daily booking update — <date label>`` subject, and plain + HTML English
bodies that show the four counts — booked, cancelled, the one-decimal 7-day
average and today's scheduled. The four numbers are what AC1's email displays,
so the mapping is pinned here before the job wires it into an outbox envelope.
"""

import pytest

from app.mapping.email_service import DailyUpdateEmail, to_daily_update_email


def test_to_daily_update_email_maps_owner_and_subject():
    email = to_daily_update_email(
        owner_email="owner@example.com",
        date_label="Monday 8 June",
        booked=6,
        cancelled=1,
        seven_day_average=2.0,
        scheduled_today=3,
    )

    assert isinstance(email, DailyUpdateEmail)
    assert email.to == "owner@example.com"
    assert email.subject == "Daily booking update — Monday 8 June"


@pytest.mark.req("UC-003.AC1")
def test_to_daily_update_email_shows_four_numbers_in_both_bodies():
    email = to_daily_update_email(
        owner_email="owner@example.com",
        date_label="Monday 8 June",
        booked=6,
        cancelled=1,
        seven_day_average=2.0,
        scheduled_today=3,
    )

    # booked=6, cancelled=1, average=2.0 and scheduled_today=3 are the only digit
    # runs in the bodies, so presence proves each number is rendered.
    for body in (email.text_body, email.html_body):
        assert "6" in body
        assert "1" in body
        assert "2.0" in body
        assert "3" in body


@pytest.mark.req("UC-003.AC1")
def test_to_daily_update_email_rounds_average_to_one_decimal():
    email = to_daily_update_email(
        owner_email="owner@example.com",
        date_label="Monday 8 June",
        booked=6,
        cancelled=1,
        seven_day_average=12.34,
        scheduled_today=3,
    )

    for body in (email.text_body, email.html_body):
        assert "12.3" in body
        assert "12.34" not in body


def test_to_daily_update_email_shows_zeroes_on_empty_day():
    email = to_daily_update_email(
        owner_email="owner@example.com",
        date_label="Monday 8 June",
        booked=0,
        cancelled=0,
        seven_day_average=0.0,
        scheduled_today=0,
    )

    for body in (email.text_body, email.html_body):
        assert "0" in body
