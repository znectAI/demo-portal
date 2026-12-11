"""Google calendar consent-screen URL (S1).

Covers ``app/integrations/google_calendar.authorization_url`` and its base URL constant:
the OAuth 2.0 consent URL carries ``client_id``, ``redirect_uri``, ``response_type=code``,
the space-joined ``calendar.events`` + ``calendar.freebusy`` scopes, ``access_type=offline``,
``prompt=consent`` and the caller's ``state`` (AC1, the R-INT-5 connect flow). The URL is
built with ``urllib.parse.urlencode``, so ``parse_qs`` recovers each parameter.
"""

from urllib.parse import parse_qs, urlsplit

import pytest

from app.integrations.google_calendar import (
    GOOGLE_CALENDAR_SCOPES,
    GOOGLE_OAUTH_AUTHORIZE_URL,
    authorization_url,
)

# Neutral placeholders, not credentials: the consent URL is assembled client-side and no
# request is ever made.
_CLIENT_ID = "portal-client-id"
_REDIRECT_URI = "https://portal.example.com/google/callback"
_STATE = "session-state-value"


@pytest.mark.req("P-ADR-004")
def test_google_oauth_authorize_url_constant():
    assert GOOGLE_OAUTH_AUTHORIZE_URL == "https://accounts.google.com/o/oauth2/v2/auth"


@pytest.mark.req("P-ADR-004")
def test_authorization_url_includes_scopes_and_state():
    url = authorization_url(client_id=_CLIENT_ID, redirect_uri=_REDIRECT_URI, state=_STATE)

    parsed = urlsplit(url)
    assert parsed.scheme == "https"
    assert parsed.netloc == "accounts.google.com"
    assert parsed.path == "/o/oauth2/v2/auth"
    assert parsed.fragment == ""

    query = parse_qs(parsed.query)
    assert query["client_id"] == [_CLIENT_ID]
    assert query["redirect_uri"] == [_REDIRECT_URI]
    assert query["response_type"] == ["code"]
    assert query["scope"] == [
        "https://www.googleapis.com/auth/calendar.events "
        "https://www.googleapis.com/auth/calendar.freebusy"
    ]
    assert query["scope"] == [" ".join(GOOGLE_CALENDAR_SCOPES)]
    assert query["access_type"] == ["offline"]
    assert query["prompt"] == ["consent"]
    assert query["state"] == [_STATE]
