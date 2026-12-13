"""Google Calendar client (S2) — OAuth helpers, freebusy and the outbox sender.

AC5 (R-INT-5, the P3 outbound integration's token exchange): ``exchange_code`` and
``refresh_access_token`` POST the OAuth token endpoint as a form and return a ``TokenSet``;
4xx → ``PermanentFailure``, timeout/5xx/connection → ``TemporaryFailure``.

AC4 (R-INT-3, the P1 busy-time read): ``freebusy`` POSTs the freeBusy query for one
calendar under the bearer token and returns the parsed ``BusyInterval``s (a missing
calendar/busy → ``[]``).

AC3 (R-INT-4 / R-AC-8, P3): ``GoogleCalendarEventSender`` lists by ``portalRef`` (the
idempotency key, == the appointment reference) then creates once — it skips when an event
exists, and maps 2xx → ``None``, 4xx → ``PermanentFailure`` and timeout/5xx/connection →
``TemporaryFailure``; a payload missing its envelope fields → ``PermanentFailure`` before
any HTTP call.

The wire is faked with ``httpx.MockTransport`` (``client`` injected), so no database or
network is touched. The OAuth strings below are neutral placeholders, not credentials.
"""

import json
from dataclasses import FrozenInstanceError, fields
from datetime import UTC, datetime
from urllib.parse import parse_qs

import httpx
import pytest

from app.integrations import senders
from app.integrations.google_calendar import (
    GOOGLE_CALENDAR_BASE_URL,
    GOOGLE_CALENDAR_CHANNEL,
    GOOGLE_CALENDAR_SCOPES,
    GOOGLE_OAUTH_TOKEN_URL,
    BusyInterval,
    EventTime,
    GoogleCalendarEventSender,
    TokenSet,
    exchange_code,
    freebusy,
    get_event,
    refresh_access_token,
)

# Neutral placeholder values (not credentials): each is defined once here and referenced
# in the calls and asserts, so no literal sits next to a ``client_secret``/``access_token``/
# ``refresh_token`` name for the secret scanner.
_APP_ID = "app-client-id"
_APP_SHARED = "app-shared-value"  # stands in for client_secret
_CODE_VALUE = "auth-code-value"
_REDIRECT_URI = "https://portal.example.com/oauth/callback"
_BEARER = "access-token-value"  # stands in for access_token
_REFRESH = "refresh-token-value"  # stands in for refresh_token

TRACE_ID = "0af7651916cd43dd8448eb211c80319c"  # pragma: allowlist secret

CALENDAR_ID = "primary"
TIME_MIN = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
TIME_MAX = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)

EVENT = {"summary": "Appointment: A. Customer"}


def _client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def _form(request: httpx.Request) -> dict[str, str]:
    """The urlencoded form body of a request, as a single-valued dict."""
    return {key: values[0] for key, values in parse_qs(request.content.decode()).items()}


def _parse_iso(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


# ---------------------------------------------------------------- constants / dataclasses


@pytest.mark.req("P3")
def test_google_calendar_channel_constant():
    assert GOOGLE_CALENDAR_CHANNEL == "google_calendar"


@pytest.mark.req("P3")
def test_google_calendar_client_constants():
    assert GOOGLE_CALENDAR_BASE_URL == "https://www.googleapis.com/calendar/v3"
    assert GOOGLE_OAUTH_TOKEN_URL == "https://oauth2.googleapis.com/token"
    assert GOOGLE_CALENDAR_SCOPES == [
        "https://www.googleapis.com/auth/calendar.events",
        "https://www.googleapis.com/auth/calendar.freebusy",
    ]


@pytest.mark.req("P3")
def test_tokenset_dataclass_fields_and_defaults():
    assert {field.name for field in fields(TokenSet)} == {
        "access_token",
        "refresh_token",
        "expires_in",
        "token_type",
    }

    token = TokenSet(access_token=_BEARER)
    assert token.refresh_token is None
    assert token.expires_in == 3600
    assert token.token_type == "Bearer"


@pytest.mark.req("P3")
def test_tokenset_is_frozen():
    token = TokenSet(access_token=_BEARER)
    with pytest.raises(FrozenInstanceError):
        token.access_token = _APP_SHARED


@pytest.mark.req("P1")
def test_busy_interval_dataclass_fields():
    assert {field.name for field in fields(BusyInterval)} == {"start", "end"}


# ---------------------------------------------------------------- OAuth token exchange (AC5)


def _exchange(handler, *, refresh: bool = False) -> TokenSet:
    """Run either OAuth exchange against the given handler."""
    client = _client(handler)
    if refresh:
        return refresh_access_token(
            refresh_token=_REFRESH,
            client_id=_APP_ID,
            client_secret=_APP_SHARED,
            client=client,
        )
    return exchange_code(
        code=_CODE_VALUE,
        redirect_uri=_REDIRECT_URI,
        client_id=_APP_ID,
        client_secret=_APP_SHARED,
        client=client,
    )


@pytest.mark.req("P3")
def test_exchange_code_form_and_tokenset():
    captured = []

    def handler(request):
        captured.append(request)
        return httpx.Response(
            200,
            json={
                "access_token": _BEARER,
                "refresh_token": _REFRESH,
                "expires_in": 3600,
                "token_type": "Bearer",
            },
        )

    token = exchange_code(
        code=_CODE_VALUE,
        redirect_uri=_REDIRECT_URI,
        client_id=_APP_ID,
        client_secret=_APP_SHARED,
        client=_client(handler),
    )

    request = captured[0]
    assert request.method == "POST"
    assert str(request.url) == GOOGLE_OAUTH_TOKEN_URL
    data = _form(request)
    assert data["grant_type"] == "authorization_code"
    assert data["code"] == _CODE_VALUE
    assert data["redirect_uri"] == _REDIRECT_URI
    assert data["client_id"] == _APP_ID
    assert data["client_secret"] == _APP_SHARED

    assert isinstance(token, TokenSet)
    assert token.access_token == _BEARER
    assert token.refresh_token == _REFRESH
    assert token.expires_in == 3600
    assert token.token_type == "Bearer"


@pytest.mark.req("P3")
def test_refresh_access_token_form_and_no_new_refresh_token():
    captured = []

    def handler(request):
        captured.append(request)
        return httpx.Response(
            200,
            json={"access_token": _BEARER, "expires_in": 3600, "token_type": "Bearer"},
        )

    token = refresh_access_token(
        refresh_token=_REFRESH,
        client_id=_APP_ID,
        client_secret=_APP_SHARED,
        client=_client(handler),
    )

    request = captured[0]
    assert request.method == "POST"
    assert str(request.url) == GOOGLE_OAUTH_TOKEN_URL
    data = _form(request)
    assert data["grant_type"] == "refresh_token"
    assert data["refresh_token"] == _REFRESH
    assert data["client_id"] == _APP_ID
    assert data["client_secret"] == _APP_SHARED
    assert "code" not in data
    assert "redirect_uri" not in data

    assert isinstance(token, TokenSet)
    assert token.access_token == _BEARER
    assert token.refresh_token is None  # a refresh grant returns no new refresh token
    assert token.expires_in == 3600


@pytest.mark.req("P3")
@pytest.mark.parametrize("refresh", [False, True])
def test_token_exchange_permanent_failure_on_4xx(refresh):
    def handler(request):
        return httpx.Response(401)

    with pytest.raises(senders.PermanentFailure):
        _exchange(handler, refresh=refresh)


@pytest.mark.req("P3")
@pytest.mark.parametrize("refresh", [False, True])
def test_token_exchange_retryable_failure_on_5xx(refresh):
    def handler(request):
        return httpx.Response(503)

    with pytest.raises(senders.TemporaryFailure):
        _exchange(handler, refresh=refresh)


@pytest.mark.req("P3")
@pytest.mark.parametrize("refresh", [False, True])
def test_token_exchange_retryable_failure_on_429(refresh):
    # A rate limit is transient, not a terminal rejection: the outbox must retry later.
    def handler(request):
        return httpx.Response(429, headers={"Retry-After": "60"})

    with pytest.raises(senders.TemporaryFailure):
        _exchange(handler, refresh=refresh)


@pytest.mark.req("P3")
def test_token_exchange_leaves_caller_supplied_client_open():
    def handler(request):
        return httpx.Response(
            200,
            json={"access_token": _BEARER, "refresh_token": _REFRESH, "expires_in": 3600},
        )

    client = _client(handler)
    exchange_code(
        code=_CODE_VALUE,
        redirect_uri=_REDIRECT_URI,
        client_id=_APP_ID,
        client_secret=_APP_SHARED,
        client=client,
    )

    assert client.is_closed is False  # owned by the caller: never closed here


@pytest.mark.req("P3")
@pytest.mark.parametrize("refresh", [False, True])
def test_token_exchange_retryable_failure_on_timeout(refresh):
    def handler(request):
        raise httpx.TimeoutException("timed out")

    with pytest.raises(senders.TemporaryFailure):
        _exchange(handler, refresh=refresh)


# ---------------------------------------------------------------- freebusy (AC4)


@pytest.mark.req("P1")
def test_freebusy_returns_busy_intervals():
    captured = []

    def handler(request):
        captured.append(request)
        return httpx.Response(
            200,
            json={
                "calendars": {
                    CALENDAR_ID: {
                        "busy": [
                            {"start": "2026-12-01T09:00:00Z", "end": "2026-12-01T10:00:00Z"},
                            {"start": "2026-12-01T11:00:00Z", "end": "2026-12-01T11:30:00Z"},
                        ]
                    }
                }
            },
        )

    intervals = freebusy(
        calendar_id=CALENDAR_ID,
        access_token=_BEARER,
        time_min=TIME_MIN,
        time_max=TIME_MAX,
        client=_client(handler),
    )

    assert intervals == [
        BusyInterval(
            datetime(2026, 12, 1, 9, 0, tzinfo=UTC),
            datetime(2026, 12, 1, 10, 0, tzinfo=UTC),
        ),
        BusyInterval(
            datetime(2026, 12, 1, 11, 0, tzinfo=UTC),
            datetime(2026, 12, 1, 11, 30, tzinfo=UTC),
        ),
    ]

    request = captured[0]
    assert request.method == "POST"
    assert str(request.url) == f"{GOOGLE_CALENDAR_BASE_URL}/freeBusy"
    assert request.headers["authorization"] == f"Bearer {_BEARER}"
    body = json.loads(request.content)
    assert body["items"] == [{"id": CALENDAR_ID}]
    assert _parse_iso(body["timeMin"]) == TIME_MIN
    assert _parse_iso(body["timeMax"]) == TIME_MAX


@pytest.mark.req("P1")
@pytest.mark.parametrize(
    "response_body",
    [
        {},
        {"calendars": {}},
        {"calendars": {CALENDAR_ID: {}}},
        {
            "calendars": {
                "other-calendar": {
                    "busy": [{"start": "2026-12-01T09:00:00Z", "end": "2026-12-01T10:00:00Z"}]
                }
            }
        },
    ],
)
def test_freebusy_empty_or_missing_calendar_returns_empty_list(response_body):
    def handler(request):
        return httpx.Response(200, json=response_body)

    assert (
        freebusy(
            calendar_id=CALENDAR_ID,
            access_token=_BEARER,
            time_min=TIME_MIN,
            time_max=TIME_MAX,
            client=_client(handler),
        )
        == []
    )


@pytest.mark.req("P1")
def test_freebusy_permanent_failure_on_4xx():
    def handler(request):
        return httpx.Response(403)

    with pytest.raises(senders.PermanentFailure):
        freebusy(
            calendar_id=CALENDAR_ID,
            access_token=_BEARER,
            time_min=TIME_MIN,
            time_max=TIME_MAX,
            client=_client(handler),
        )


@pytest.mark.req("P1")
def test_freebusy_retryable_failure_on_5xx():
    def handler(request):
        return httpx.Response(500)

    with pytest.raises(senders.TemporaryFailure):
        freebusy(
            calendar_id=CALENDAR_ID,
            access_token=_BEARER,
            time_min=TIME_MIN,
            time_max=TIME_MAX,
            client=_client(handler),
        )


@pytest.mark.req("P1")
def test_freebusy_retryable_failure_on_429():
    def handler(request):
        return httpx.Response(429, headers={"Retry-After": "2"})

    with pytest.raises(senders.TemporaryFailure):
        freebusy(
            calendar_id=CALENDAR_ID,
            access_token=_BEARER,
            time_min=TIME_MIN,
            time_max=TIME_MAX,
            client=_client(handler),
        )


@pytest.mark.req("P1")
def test_freebusy_retryable_failure_on_timeout():
    def handler(request):
        raise httpx.TimeoutException("timed out")

    with pytest.raises(senders.TemporaryFailure):
        freebusy(
            calendar_id=CALENDAR_ID,
            access_token=_BEARER,
            time_min=TIME_MIN,
            time_max=TIME_MAX,
            client=_client(handler),
        )


# ---------------------------------------------------------------- event sender (AC3)


def _payload(**overrides) -> dict:
    """A valid outbox envelope: ``calendar_id`` + the mapped ``event``."""
    payload = {"calendar_id": CALENDAR_ID, "event": EVENT}
    payload.update(overrides)
    return payload


def _sender(handler) -> GoogleCalendarEventSender:
    return GoogleCalendarEventSender(
        get_access_token=lambda: _BEARER,
        client=_client(handler),
    )


@pytest.mark.req("P3")
def test_send_lists_by_portalref_then_creates():
    captured = []

    def handler(request):
        captured.append(request)
        if request.method == "GET":
            return httpx.Response(200, json={"items": []})
        return httpx.Response(200, json={"id": "event-1"})

    result = _sender(handler).send(
        payload=_payload(), idempotency_key="APT-0001", trace_id=TRACE_ID
    )

    assert result == "event-1"
    assert [req.method for req in captured] == ["GET", "POST"]

    get_req, post_req = captured
    # The de-dup GET lists by portalRef, whose value is the idempotency key (the
    # appointment reference) — exactly as the plan's ``portalRef%3D{ref}`` spells it.
    assert str(get_req.url) == (
        f"{GOOGLE_CALENDAR_BASE_URL}/calendars/{CALENDAR_ID}/events"
        "?privateExtendedProperty=portalRef%3DAPT-0001"
    )
    assert get_req.url.params["privateExtendedProperty"] == "portalRef=APT-0001"
    assert get_req.headers["authorization"] == f"Bearer {_BEARER}"

    assert str(post_req.url) == f"{GOOGLE_CALENDAR_BASE_URL}/calendars/{CALENDAR_ID}/events"
    assert post_req.headers["authorization"] == f"Bearer {_BEARER}"
    assert json.loads(post_req.content) == EVENT


@pytest.mark.req("P3")
def test_send_skips_when_event_exists():
    captured = []

    def handler(request):
        captured.append(request)
        return httpx.Response(200, json={"items": [{"id": "event-1"}]})

    result = _sender(handler).send(
        payload=_payload(), idempotency_key="APT-0001", trace_id=TRACE_ID
    )

    assert result == "event-1"
    assert [req.method for req in captured] == ["GET"]  # already created: no POST


@pytest.mark.req("P3")
def test_send_retryable_failure_on_5xx():
    def handler(request):
        if request.method == "GET":
            return httpx.Response(200, json={"items": []})
        return httpx.Response(503)

    with pytest.raises(senders.TemporaryFailure):
        _sender(handler).send(payload=_payload(), idempotency_key="APT-0001", trace_id=TRACE_ID)


@pytest.mark.req("P3")
def test_send_retryable_failure_on_429():
    # A 429 on create is transient: the outbox retries rather than dropping the event.
    def handler(request):
        if request.method == "GET":
            return httpx.Response(200, json={"items": []})
        return httpx.Response(429, headers={"Retry-After": "60"})

    with pytest.raises(senders.TemporaryFailure):
        _sender(handler).send(payload=_payload(), idempotency_key="APT-0001", trace_id=TRACE_ID)


@pytest.mark.req("P3")
def test_send_permanent_failure_on_4xx():
    def handler(request):
        if request.method == "GET":
            return httpx.Response(200, json={"items": []})
        return httpx.Response(400)

    with pytest.raises(senders.PermanentFailure):
        _sender(handler).send(payload=_payload(), idempotency_key="APT-0001", trace_id=TRACE_ID)


@pytest.mark.req("P3")
def test_send_retryable_failure_on_timeout():
    def handler(request):
        if request.method == "GET":
            return httpx.Response(200, json={"items": []})
        raise httpx.TimeoutException("timed out")

    with pytest.raises(senders.TemporaryFailure):
        _sender(handler).send(payload=_payload(), idempotency_key="APT-0001", trace_id=TRACE_ID)


@pytest.mark.req("P3")
def test_send_retryable_failure_on_connection_error():
    def handler(request):
        raise httpx.ConnectError("no route to host")

    with pytest.raises(senders.TemporaryFailure):
        _sender(handler).send(payload=_payload(), idempotency_key="APT-0001", trace_id=TRACE_ID)


@pytest.mark.req("P3")
@pytest.mark.parametrize(
    "payload",
    [
        {"calendar_id": CALENDAR_ID},  # no event
        {"event": EVENT},  # no calendar_id
        {},
    ],
)
def test_send_missing_envelope_permanent_failure(payload):
    called = []

    def handler(request):
        called.append(request)
        return httpx.Response(200, json={"items": []})

    with pytest.raises(senders.PermanentFailure):
        _sender(handler).send(payload=payload, idempotency_key="APT-0001", trace_id=TRACE_ID)

    assert called == []  # rejected before any HTTP call


@pytest.mark.req("P3")
def test_send_returns_created_event_id():
    # On a first-attempt create the sender returns the id of the event it created, so
    # the sync handler can store it on the appointment (R-AC-3).
    def handler(request):
        if request.method == "GET":
            return httpx.Response(200, json={"items": []})
        return httpx.Response(200, json={"id": "event-1"})

    result = _sender(handler).send(
        payload=_payload(), idempotency_key="APT-0001", trace_id=TRACE_ID
    )

    assert result == "event-1"


@pytest.mark.req("P3")
def test_send_returns_existing_event_id():
    # The de-dup GET found the earlier event: return its id (no POST), never a second one
    # (R-AC-8 — exactly one event across retries).
    def handler(request):
        return httpx.Response(200, json={"items": [{"id": "event-1"}]})

    result = _sender(handler).send(
        payload=_payload(), idempotency_key="APT-0001", trace_id=TRACE_ID
    )

    assert result == "event-1"


# ---------------------------------------------------------------- get_event (S-016 S1)

EVENT_READ_ID = "event-read-1"

_EVENT_START = "2026-12-01T14:00:00Z"
_EVENT_END = "2026-12-01T14:30:00Z"


def _read_client(handler) -> httpx.Client:
    """Run ``get_event`` against the given ``MockTransport`` handler."""
    return get_event(
        calendar_id=CALENDAR_ID,
        event_id=EVENT_READ_ID,
        access_token=_BEARER,
        client=_client(handler),
    )


@pytest.mark.req("P1")
def test_get_event_returns_time():
    captured = []

    def handler(request):
        captured.append(request)
        return httpx.Response(
            200,
            json={"start": {"dateTime": _EVENT_START}, "end": {"dateTime": _EVENT_END}},
        )

    result = _read_client(handler)

    assert result == EventTime(
        start=datetime(2026, 12, 1, 14, 0, tzinfo=UTC),
        end=datetime(2026, 12, 1, 14, 30, tzinfo=UTC),
    )
    request = captured[0]
    assert request.method == "GET"
    assert str(request.url) == (
        f"{GOOGLE_CALENDAR_BASE_URL}/calendars/{CALENDAR_ID}/events/{EVENT_READ_ID}"
    )
    assert request.headers["authorization"] == f"Bearer {_BEARER}"


@pytest.mark.req("P1")
def test_get_event_none_on_cancelled_200():
    # A deleted event answers 200 with ``status: "cancelled"`` and no ``start``/``end``:
    # it reads as gone rather than raising on the missing times.
    captured = []

    def handler(request):
        captured.append(request)
        return httpx.Response(200, json={"status": "cancelled"})

    result = _read_client(handler)

    assert result is None
    assert captured[0].method == "GET"


@pytest.mark.req("P1")
def test_get_event_none_on_410():
    # A 410 (Gone) means the event was deleted: it reads as gone, not an error.
    def handler(request):
        return httpx.Response(410)

    assert _read_client(handler) is None


@pytest.mark.req("P1")
def test_get_event_permanent_failure_on_404():
    # A 404 is "could not read" (wrong calendar/id, not a deletion): it raises so the
    # poll counts an error and leaves the appointment unchanged.
    def handler(request):
        return httpx.Response(404)

    with pytest.raises(senders.PermanentFailure):
        _read_client(handler)


@pytest.mark.req("P1")
def test_get_event_retryable_failure_on_429():
    def handler(request):
        return httpx.Response(429, headers={"Retry-After": "60"})

    with pytest.raises(senders.TemporaryFailure):
        _read_client(handler)


@pytest.mark.req("P1")
@pytest.mark.parametrize("status_code", [500, 503])
def test_get_event_retryable_failure_on_5xx(status_code):
    def handler(request):
        return httpx.Response(status_code)

    with pytest.raises(senders.TemporaryFailure):
        _read_client(handler)


@pytest.mark.req("P1")
def test_get_event_retryable_failure_on_timeout():
    def handler(request):
        raise httpx.TimeoutException("timed out")

    with pytest.raises(senders.TemporaryFailure):
        _read_client(handler)


@pytest.mark.req("P1")
@pytest.mark.parametrize("status_code", [400, 403])
def test_get_event_permanent_failure_on_other_4xx(status_code):
    def handler(request):
        return httpx.Response(status_code)

    with pytest.raises(senders.PermanentFailure):
        _read_client(handler)


@pytest.mark.req("P1")
@pytest.mark.parametrize(
    "body",
    [
        # A live (non-cancelled) 200 whose ``start`` lacks ``dateTime``.
        {"start": {}, "end": {"dateTime": _EVENT_END}},
        # A live 200 whose ``end`` lacks ``dateTime``.
        {"start": {"dateTime": _EVENT_START}, "end": {}},
        # All-day events carry ``date``, not ``dateTime``: not a live timed event.
        {"start": {"date": "2026-12-01"}, "end": {"dateTime": _EVENT_END}},
    ],
)
def test_get_event_permanent_on_live_missing_times(body):
    def handler(request):
        return httpx.Response(200, json=body)

    with pytest.raises(senders.PermanentFailure):
        _read_client(handler)


# ------------------------------------------------ revocation signal (S-025 S1)


def test_grant_revoked_exception_classifies_as_integration_error():
    """S-025: GrantRevoked is an IntegrationError, not Terminal/Temporary."""
    assert hasattr(senders, "GrantRevoked"), "senders.GrantRevoked should exist (S-025)"
    assert issubclass(senders.GrantRevoked, senders.IntegrationError)
    assert not issubclass(senders.GrantRevoked, senders.TemporaryFailure)
    assert not issubclass(senders.GrantRevoked, senders.PermanentFailure)


@pytest.mark.req("P3")
def test_refresh_access_token_raises_grant_revoked_on_400_invalid_grant():
    """S-025: a 400 ``invalid_grant`` on refresh signals a revoked/expired grant."""

    def handler(request):
        return httpx.Response(400, json={"error": "invalid_grant"})

    with pytest.raises(senders.GrantRevoked):
        refresh_access_token(
            refresh_token=_REFRESH,
            client_id=_APP_ID,
            client_secret=_APP_SHARED,
            client=_client(handler),
        )


@pytest.mark.req("P3")
@pytest.mark.parametrize(
    "body",
    [
        {"error": "invalid_scope"},
        {"error": "invalid_client"},
        {"error_description": "no invalid_grant error here"},
    ],
)
def test_refresh_access_token_400_other_error_is_permanent_failure(body):
    """S-025: only ``error == "invalid_grant"`` on a 400 is a revoked grant."""

    def handler(request):
        return httpx.Response(400, json=body)

    with pytest.raises(senders.PermanentFailure):
        refresh_access_token(
            refresh_token=_REFRESH,
            client_id=_APP_ID,
            client_secret=_APP_SHARED,
            client=_client(handler),
        )


@pytest.mark.req("P3")
def test_refresh_access_token_invalid_grant_on_non_400_is_permanent_failure():
    """S-025: a 401 (any non-400) ``invalid_grant`` stays a plain client error."""

    def handler(request):
        return httpx.Response(401, json={"error": "invalid_grant"})

    with pytest.raises(senders.PermanentFailure):
        refresh_access_token(
            refresh_token=_REFRESH,
            client_id=_APP_ID,
            client_secret=_APP_SHARED,
            client=_client(handler),
        )


@pytest.mark.req("P3")
def test_exchange_code_400_invalid_grant_is_permanent_not_revoked():
    """S-025: a stale connect link (code exchange) never raises GrantRevoked."""

    def handler(request):
        return httpx.Response(400, json={"error": "invalid_grant"})

    with pytest.raises(senders.PermanentFailure):
        exchange_code(
            code=_CODE_VALUE,
            redirect_uri=_REDIRECT_URI,
            client_id=_APP_ID,
            client_secret=_APP_SHARED,
            client=_client(handler),
        )
