"""Google Calendar free/busy re-check (S3) — ``recheck_freebusy`` (UC-001.AC9).

``recheck_freebusy`` wraps the existing ``freebusy`` in its own ``httpx.Client`` carrying the
3-second timeout (R-INT-4 / AC9): a quick success yields fresh intervals; a slow or failing
call falls back to the caller's cached intervals. The wire is faked with
``httpx.MockTransport`` and the module-level ``httpx.Client`` is monkeypatched so the re-check's
timeout can be observed, matching the plan's "short injected client" unit approach.
"""

from datetime import UTC, datetime

import httpx
import pytest

import app.integrations.google_calendar as gcal
from app.integrations.google_calendar import BusyInterval

# Placeholder, not a credential: a neutral constant keeps a literal away from the
# ``access_token=`` keyword for the secret scanner.
_BEARER = "access-token-value"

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
