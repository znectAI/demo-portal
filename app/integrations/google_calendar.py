"""Google Calendar client (httpx): OAuth token exchange, free/busy reads, event sender.

Outbound (P3) event creation runs through the outbox: ``GoogleCalendarEventSender``
de-duplicates by listing events that carry the ``portalRef`` private extended property
(the appointment reference, == the outbox idempotency key) and only then POSTs the event,
so a retry never creates a second event (R-AC-8). Read-only (P1) ``freebusy`` POSTs the
freeBusy query for one calendar under the bearer token and returns the parsed busy
intervals. ``exchange_code``/``refresh_access_token`` perform the OAuth 2.0 token
exchanges (R-INT-5).

Only integrations imports ``httpx`` (P-ADR-006 rule 4). Errors reuse the sender contract's
``TemporaryFailure`` (timeout/429/5xx/connection) and ``PermanentFailure`` (4xx or a missing
envelope field), so the outbox retries or abandons identically to the email sender.
"""

from collections.abc import Callable, Mapping
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlencode

import httpx

from app.integrations import senders

GOOGLE_CALENDAR_CHANNEL = "google_calendar"
GOOGLE_CALENDAR_BASE_URL = "https://www.googleapis.com/calendar/v3"
GOOGLE_OAUTH_AUTHORIZE_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_OAUTH_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_CALENDAR_SCOPES = [
    "https://www.googleapis.com/auth/calendar.events",
    "https://www.googleapis.com/auth/calendar.freebusy",
]


@dataclass(frozen=True)
class TokenSet:
    """The OAuth response: the short-lived access token plus the stored refresh token."""

    access_token: str
    refresh_token: str | None = None
    expires_in: int = 3600
    token_type: str = "Bearer"


@dataclass(frozen=True)
class BusyInterval:
    """One busy stretch of the calendar, in UTC."""

    start: datetime
    end: datetime


@dataclass(frozen=True)
class EventTime:
    """A live event's start/end instants, in UTC (S-016)."""

    start: datetime
    end: datetime


def _call(
    client: httpx.Client,
    method: str,
    url: str,
    *,
    context: str,
    gone_ok: bool = False,
    **kwargs: Any,
) -> httpx.Response:
    """Run one request and map transport/HTTP errors onto the sender contract.

    2xx returns the response for the caller to parse; a definite 4xx raises
    ``PermanentFailure``. A rate limit (429) is retryable rather than terminal —
    Google may ask for a later attempt in ``Retry-After``, but the outbox has no
    sender-supplied delay, so the normal capped exponential backoff (NFR-4) applies.
    Likewise a timeout/connection error or any other non-2xx status raises
    ``TemporaryFailure`` (worth a later retry).

    With ``gone_ok`` the caller opts into treating 410 (Gone) as "not found" rather than
    a permanent error: that response is returned for the caller to translate into its
    own "gone" result instead of raising. A 404 stays a definite client error — the
    caller counts it as a "could not read" error rather than a deletion.
    """
    try:
        response = client.request(method, url, **kwargs)
    except httpx.RequestError as exc:
        raise senders.TemporaryFailure(f"{context}: {exc}") from exc

    if response.status_code == 429:
        raise senders.TemporaryFailure(f"{context} rate limited: HTTP 429")
    if gone_ok and response.status_code == 410:
        return response
    if response.is_client_error:
        raise senders.PermanentFailure(f"{context}: HTTP {response.status_code}")
    if not response.is_success:
        raise senders.TemporaryFailure(f"{context} unavailable: HTTP {response.status_code}")
    return response


def _owned_client(client: httpx.Client | None) -> AbstractContextManager[httpx.Client]:
    """Yield ``client`` when supplied (left open), else a new client closed on exit.

    The token-exchange and freebusy helpers accept a caller-owned ``httpx.Client`` (so
    the Confirm re-check can impose its 3-second timeout); when the caller passes none,
    the helper owns the default client and must close it rather than leak the socket.
    """
    if client is None:
        return httpx.Client()
    return nullcontext(client)


def _parse_instant(value: str) -> datetime:
    """Parse a Google instant (``…Z``) into an aware UTC datetime."""
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(UTC)


def _token_set(body: Mapping[str, Any]) -> TokenSet:
    """Build a ``TokenSet`` from a 2xx token-endpoint body (refresh grant omits the key)."""
    return TokenSet(
        access_token=str(body["access_token"]),
        refresh_token=body.get("refresh_token"),
        expires_in=body.get("expires_in", 3600),
        token_type=body.get("token_type", "Bearer"),
    )


def _exchange(
    *,
    client: httpx.Client,
    data: Mapping[str, str],
    revoked_on_invalid_grant: bool = False,
) -> TokenSet:
    """POST the token endpoint and map the answer onto the sender contract.

    ``revoked_on_invalid_grant`` is set only by the refresh path: a 400 whose JSON body
    carries ``error == "invalid_grant"`` means Google rejected the stored refresh token
    as revoked or expired, so that path raises ``GrantRevoked`` before the standard 4xx
    mapping. The code-exchange path leaves it ``False`` — a stale connect link raises
    ``PermanentFailure`` like any other rejected 4xx, never ``GrantRevoked``.
    """
    try:
        response = client.request("POST", GOOGLE_OAUTH_TOKEN_URL, data=data)
    except httpx.RequestError as exc:
        raise senders.TemporaryFailure(f"Google OAuth token exchange: {exc}") from exc

    if revoked_on_invalid_grant and response.status_code == 400:
        try:
            body = response.json()
        except ValueError:
            body = {}
        if body.get("error") == "invalid_grant":
            raise senders.GrantRevoked(
                "Google OAuth refresh token was rejected as revoked or expired"
            )
    if response.status_code == 429:
        raise senders.TemporaryFailure("Google OAuth token exchange rate limited: HTTP 429")
    if response.is_client_error:
        raise senders.PermanentFailure(f"Google OAuth token exchange: HTTP {response.status_code}")
    if not response.is_success:
        raise senders.TemporaryFailure(
            f"Google OAuth token exchange unavailable: HTTP {response.status_code}"
        )
    return _token_set(response.json())


def authorization_url(*, client_id: str, redirect_uri: str, state: str) -> str:
    """Build the Google consent-screen URL for the OAuth connect flow (R-INT-5).

    ``access_type=offline`` + ``prompt=consent`` make Google always return a refresh
    token; ``state`` is the caller's CSRF token, verified on the callback.
    """
    return (
        GOOGLE_OAUTH_AUTHORIZE_URL
        + "?"
        + urlencode(
            {
                "client_id": client_id,
                "redirect_uri": redirect_uri,
                "response_type": "code",
                "scope": " ".join(GOOGLE_CALENDAR_SCOPES),
                "access_type": "offline",
                "prompt": "consent",
                "state": state,
            }
        )
    )


def exchange_code(
    *,
    code: str,
    redirect_uri: str,
    client_id: str,
    client_secret: str,
    client: httpx.Client | None = None,
) -> TokenSet:
    """Exchange an authorization code for a ``TokenSet`` (R-INT-5)."""
    with _owned_client(client) as owned:
        return _exchange(
            client=owned,
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": redirect_uri,
                "client_id": client_id,
                "client_secret": client_secret,
            },
        )


def refresh_access_token(
    *,
    refresh_token: str,
    client_id: str,
    client_secret: str,
    client: httpx.Client | None = None,
) -> TokenSet:
    """Refresh an access token from a stored refresh token (R-INT-5).

    A refresh grant yields no new refresh token, so ``TokenSet.refresh_token`` stays
    ``None`` and the caller keeps the one it already holds.
    """
    with _owned_client(client) as owned:
        return _exchange(
            client=owned,
            data={
                "grant_type": "refresh_token",
                "refresh_token": refresh_token,
                "client_id": client_id,
                "client_secret": client_secret,
            },
            revoked_on_invalid_grant=True,
        )


def recheck_access_token(
    *,
    refresh_token: str,
    client_id: str,
    client_secret: str,
    timeout_seconds: float = 3.0,
) -> str | None:
    """Refresh the access token for the Confirm re-check under a short timeout.

    R-INT-4 / UC-001.AC9: like ``recheck_freebusy``, the token call gets its own
    ``httpx.Client`` carrying the same 3-second timeout, so a stalled OAuth round-trip
    can never block or lengthen Confirm. Any failure — a timeout, an HTTP error, or a
    2xx whose body is not JSON or lacks ``access_token`` — returns ``None``, so the
    caller falls back to the cached busy intervals instead of raising out of Confirm.
    """
    client = httpx.Client(timeout=timeout_seconds)
    try:
        return refresh_access_token(
            refresh_token=refresh_token,
            client_id=client_id,
            client_secret=client_secret,
            client=client,
        ).access_token
    # Deliberately broad: any failure of the token call must fall back to the cache (AC9).
    except Exception:
        return None
    finally:
        client.close()


def freebusy(
    *,
    calendar_id: str,
    access_token: str,
    time_min: datetime,
    time_max: datetime,
    client: httpx.Client | None = None,
) -> list[BusyInterval]:
    """Read the calendar's busy intervals inside ``[time_min, time_max]`` (R-INT-3).

    A missing calendar or ``busy`` list in the response reads as no intervals. The
    caller supplies the ``httpx.Client`` so the synchronous Confirm re-check can impose
    its 3-second timeout (R-INT-4); the 5-minute poll reuses the same client.
    """
    with _owned_client(client) as owned:
        response = _call(
            owned,
            "POST",
            f"{GOOGLE_CALENDAR_BASE_URL}/freeBusy",
            context="Google Calendar freebusy",
            headers={"Authorization": f"Bearer {access_token}"},
            json={
                "timeMin": time_min.astimezone(UTC).isoformat(),
                "timeMax": time_max.astimezone(UTC).isoformat(),
                "items": [{"id": calendar_id}],
            },
        )
        calendars = response.json().get("calendars", {}) or {}
        busy = (calendars.get(calendar_id) or {}).get("busy", []) or []
        return [
            BusyInterval(start=_parse_instant(item["start"]), end=_parse_instant(item["end"]))
            for item in busy
        ]


def recheck_freebusy(
    *,
    calendar_id: str,
    access_token: str,
    time_min: datetime,
    time_max: datetime,
    cached: list[BusyInterval],
    timeout_seconds: float = 3.0,
) -> list[BusyInterval]:
    """Re-check the calendar's busy intervals at Confirm under a short timeout.

    R-INT-4 / UC-001.AC9: a quick success returns the fresh intervals; any failure — a
    timeout, an HTTP error, or a 2xx whose body cannot be parsed (e.g. a malformed
    ``calendars``/``busy`` envelope) — falls back to ``cached`` (the ≤5-minute cache) so
    Confirm never blocks or 500s on Google. The 3-second timeout keeps the synchronous
    re-check inside the 95th percentile 2-second Confirm target.
    """
    client = httpx.Client(timeout=timeout_seconds)
    try:
        return freebusy(
            calendar_id=calendar_id,
            access_token=access_token,
            time_min=time_min,
            time_max=time_max,
            client=client,
        )
    # Deliberately broad: any read/parse failure must fall back to the cache (AC9).
    except Exception:
        return cached
    finally:
        client.close()


def get_event(
    *,
    calendar_id: str,
    event_id: str,
    access_token: str,
    client: httpx.Client | None = None,
) -> EventTime | None:
    """Read one event by id (S-016).

    Returns ``EventTime`` for a live timed event; ``None`` when the event is gone —
    HTTP 410, or a 200 whose body has ``status: "cancelled"`` (a cancelled event has
    no required ``start``/``end``). A live 200 missing
    ``start.dateTime``/``end.dateTime`` raises ``PermanentFailure``; other 4xx
    (including 404 "could not read") too; 429/5xx/timeout raise ``TemporaryFailure``.
    """
    url = f"{GOOGLE_CALENDAR_BASE_URL}/calendars/{calendar_id}/events/{event_id}"
    with _owned_client(client) as owned:
        response = _call(
            owned,
            "GET",
            url,
            context="Google Calendar event read",
            gone_ok=True,
            headers={"Authorization": f"Bearer {access_token}"},
        )
        if response.status_code == 410:
            return None
        body = response.json()
        if body.get("status") == "cancelled":
            return None
        start = (body.get("start") or {}).get("dateTime")
        end = (body.get("end") or {}).get("dateTime")
        if not start or not end:
            raise senders.PermanentFailure(
                "Google Calendar event read: live 200 is missing start/end dateTime"
            )
        return EventTime(start=_parse_instant(start), end=_parse_instant(end))


class GoogleCalendarEventSender:
    """Create one Google Calendar event per outbox payload, idempotently (P3)."""

    def __init__(
        self,
        *,
        get_access_token: Callable[[], str],
        client: httpx.Client | None = None,
    ) -> None:
        self._get_access_token = get_access_token
        self._client = client if client is not None else httpx.Client()

    def send(
        self,
        *,
        payload: Mapping[str, Any],
        idempotency_key: str,
        trace_id: str,
    ) -> str:
        """Deliver ``payload`` (``{"calendar_id", "event"}``); see module docstring.

        ``idempotency_key`` is the appointment reference (== ``portalRef``) and is the
        only de-duplication Google offers (no ``Idempotency-Key`` header): list first,
        create only when nothing carries it (R-AC-8). Returns the Google event id —
        the matched item's on a previous attempt, else the created event's (R-AC-3).
        ``trace_id`` is accepted for the sender contract; Google takes no correlation
        header, so nothing is sent (CR-2).
        """
        calendar_id = payload.get("calendar_id")
        if not calendar_id:
            raise senders.PermanentFailure("google calendar payload is missing its 'calendar_id'")
        event = payload.get("event")
        if not isinstance(event, Mapping):
            raise senders.PermanentFailure("google calendar payload is missing its 'event'")

        token = self._get_access_token()
        headers = {"Authorization": f"Bearer {token}"}
        events_url = f"{GOOGLE_CALENDAR_BASE_URL}/calendars/{calendar_id}/events"

        listed = _call(
            self._client,
            "GET",
            events_url,
            context="Google Calendar event list",
            headers=headers,
            params={"privateExtendedProperty": f"portalRef={idempotency_key}"},
        )
        items = listed.json().get("items")
        if items:
            return items[0]["id"]  # already created on a prior attempt (R-AC-8)

        created = _call(
            self._client,
            "POST",
            events_url,
            context="Google Calendar event create",
            headers=headers,
            json=event,
        )
        return created.json()["id"]
