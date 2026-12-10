"""Google Calendar Confirm re-check (S3) — ``recheck_freebusy`` / ``recheck_access_token``.

``recheck_freebusy`` wraps the existing ``freebusy`` in its own ``httpx.Client`` carrying the
3-second timeout (R-INT-4 / AC9): a quick success yields fresh intervals; a slow or failing
call falls back to the caller's cached intervals. ``recheck_access_token`` does the same for
the token refresh: a quick success yields the access token, any failure (including a 2xx that
is not JSON or lacks ``access_token``) returns ``None`` so Confirm falls back to the cache.
The wire is faked with ``httpx.MockTransport`` and the module-level ``httpx.Client`` is
monkeypatched so the re-check's timeout can be observed, matching the plan's "short injected
client" unit approach.
"""

from datetime import UTC, datetime

import httpx
import pytest

import app.integrations.google_calendar as gcal
from app.integrations.google_calendar import BusyInterval

# Placeholders, not credentials: neutral constants keep literals away from the
# ``access_token=``/``refresh_token=``/``client_secret=`` keywords for the secret scanner.
_BEARER = "access-token-value"
_REFRESH = "refresh-token-value"
_APP_ID = "app-client-id"
_APP_SHARED = "app-shared-value"

TIME_MIN = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
TIME_MAX = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)

_CACHED = [
    BusyInterval(
        datetime(2026, 12, 1, 8, 0, tzinfo=UTC),
        datetime(2026, 12, 1, 9, 0, tzinfo=UTC),
    )
]
_FRESH = [
    BusyInterval(
        datetime(2026, 12, 1, 9, 0, tzinfo=UTC),
        datetime(2026, 12, 1, 10, 0, tzinfo=UTC),
    )
]


def _recheck(monkeypatch, handler, *, timeout_seconds: float | None = None):
    """Run ``recheck_freebusy`` with a MockTransport client; return (result, timeouts)."""
    timeouts: list[float | None] = []
    real_client = httpx.Client  # captured before httpx.Client is swapped out below

    def factory(timeout: float | None = None):
        timeouts.append(timeout)
        return real_client(transport=httpx.MockTransport(handler), timeout=timeout)

    monkeypatch.setattr(gcal.httpx, "Client", factory)

    kwargs = dict(
        calendar_id="primary",
        access_token=_BEARER,
        time_min=TIME_MIN,
        time_max=TIME_MAX,
        cached=_CACHED,
    )
    if timeout_seconds is not None:
        kwargs["timeout_seconds"] = timeout_seconds
    return gcal.recheck_freebusy(**kwargs), timeouts


@pytest.mark.req("UC-001.AC9")
def test_recheck_returns_fresh_intervals_on_quick_success(monkeypatch):
    def handler(request):
        return httpx.Response(
            200,
            json={
                "calendars": {
                    "primary": {
                        "busy": [{"start": "2026-12-01T09:00:00Z", "end": "2026-12-01T10:00:00Z"}]
                    }
                }
            },
        )

    result, _ = _recheck(monkeypatch, handler)

    assert result == _FRESH
    assert result != _CACHED


@pytest.mark.req("UC-001.AC9")
def test_recheck_returns_cached_on_slow_freebusy(monkeypatch):
    def handler(request):
        raise httpx.TimeoutException("timed out")

    result, _ = _recheck(monkeypatch, handler)

    assert result == _CACHED


@pytest.mark.req("UC-001.AC9")
def test_recheck_returns_cached_on_freebusy_5xx(monkeypatch):
    def handler(request):
        return httpx.Response(503)

    result, _ = _recheck(monkeypatch, handler)

    assert result == _CACHED


@pytest.mark.req("UC-001.AC9")
def test_recheck_returns_cached_on_freebusy_4xx(monkeypatch):
    def handler(request):
        return httpx.Response(403)

    result, _ = _recheck(monkeypatch, handler)

    assert result == _CACHED


@pytest.mark.req("UC-001.AC9")
def test_recheck_returns_cached_on_malformed_200_body(monkeypatch):
    def handler(request):
        # A 2xx whose body is not JSON (or otherwise unparseable) raises inside
        # ``response.json()``; Confirm must still fall back to the cache rather than 500.
        return httpx.Response(200, content=b"<html>not json</html>")

    result, _ = _recheck(monkeypatch, handler)

    assert result == _CACHED


@pytest.mark.req("UC-001.AC9")
def test_recheck_returns_cached_on_malformed_busy_item(monkeypatch):
    def handler(request):
        # A busy item missing its start/end keys raises inside the parser (KeyError), which
        # must also fall back to the cache.
        return httpx.Response(
            200, json={"calendars": {"primary": {"busy": [{"start": "2026-12-01T09:00:00Z"}]}}}
        )

    result, _ = _recheck(monkeypatch, handler)

    assert result == _CACHED


@pytest.mark.req("UC-001.AC9")
def test_recheck_default_timeout_is_three_seconds(monkeypatch):
    def handler(request):
        return httpx.Response(200, json={"calendars": {}})

    _, timeouts = _recheck(monkeypatch, handler)

    assert timeouts == [3.0]


@pytest.mark.req("UC-001.AC9")
def test_recheck_honours_injected_timeout(monkeypatch):
    def handler(request):
        return httpx.Response(200, json={"calendars": {}})

    _, timeouts = _recheck(monkeypatch, handler, timeout_seconds=0.5)

    assert timeouts == [0.5]


# ----------------------------------------------------------------- token re-check (AC9)


def _recheck_token(monkeypatch, handler, *, timeout_seconds: float | None = None):
    """Run ``recheck_access_token`` with a MockTransport client; return (result, timeouts)."""
    timeouts: list[float | None] = []
    real_client = httpx.Client  # captured before httpx.Client is swapped out below

    def factory(timeout: float | None = None):
        timeouts.append(timeout)
        return real_client(transport=httpx.MockTransport(handler), timeout=timeout)

    monkeypatch.setattr(gcal.httpx, "Client", factory)

    kwargs = dict(refresh_token=_REFRESH, client_id=_APP_ID, client_secret=_APP_SHARED)
    if timeout_seconds is not None:
        kwargs["timeout_seconds"] = timeout_seconds
    return gcal.recheck_access_token(**kwargs), timeouts


@pytest.mark.req("UC-001.AC9")
def test_recheck_access_token_returns_token_on_quick_success(monkeypatch):
    def handler(request):
        return httpx.Response(200, json={"access_token": _BEARER, "expires_in": 3600})

    result, timeouts = _recheck_token(monkeypatch, handler)

    assert result == _BEARER
    assert timeouts == [3.0]


@pytest.mark.req("UC-001.AC9")
def test_recheck_access_token_none_on_slow_token_call(monkeypatch):
    def handler(request):
        raise httpx.TimeoutException("timed out")

    result, _ = _recheck_token(monkeypatch, handler)

    assert result is None


@pytest.mark.req("UC-001.AC9")
def test_recheck_access_token_none_on_non_json_200(monkeypatch):
    def handler(request):
        # A 2xx whose body is not JSON must fall back to the cache, not raise out of Confirm.
        return httpx.Response(200, content=b"<html>not json</html>")

    result, _ = _recheck_token(monkeypatch, handler)

    assert result is None


@pytest.mark.req("UC-001.AC9")
def test_recheck_access_token_none_on_missing_access_token(monkeypatch):
    def handler(request):
        # A 2xx JSON body without ``access_token`` raises a KeyError inside ``_token_set``.
        return httpx.Response(200, json={"expires_in": 3600, "token_type": "Bearer"})

    result, _ = _recheck_token(monkeypatch, handler)

    assert result is None


@pytest.mark.req("UC-001.AC9")
def test_recheck_access_token_none_on_4xx(monkeypatch):
    def handler(request):
        return httpx.Response(401)

    result, _ = _recheck_token(monkeypatch, handler)

    assert result is None


@pytest.mark.req("UC-001.AC9")
def test_recheck_access_token_none_on_5xx(monkeypatch):
    def handler(request):
        return httpx.Response(503)

    result, _ = _recheck_token(monkeypatch, handler)

    assert result is None


@pytest.mark.req("UC-001.AC9")
def test_recheck_access_token_default_timeout_is_three_seconds(monkeypatch):
    def handler(request):
        return httpx.Response(200, json={"access_token": _BEARER})

    _, timeouts = _recheck_token(monkeypatch, handler)

    assert timeouts == [3.0]


@pytest.mark.req("UC-001.AC9")
def test_recheck_access_token_honours_injected_timeout(monkeypatch):
    def handler(request):
        return httpx.Response(200, json={"access_token": _BEARER})

    _, timeouts = _recheck_token(monkeypatch, handler, timeout_seconds=0.5)

    assert timeouts == [0.5]
