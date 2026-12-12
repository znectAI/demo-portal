"""Unit tests for the S-012 Cloudflare Turnstile verify client (``app/integrations/turnstile.py``).

``verify_token`` POSTs the form-encoded ``secret`` and ``response`` (the P3 token) to
Cloudflare's siteverify endpoint and returns ``True`` only for an HTTP 200 whose JSON body
has ``success == true``. Every other outcome — ``success: false``, a non-200 status, a
malformed/missing-``success`` body, or a transport error — fails closed as ``False``. The
wire is faked with ``httpx.MockTransport`` through the injected ``client``, so no network
or real credential is touched (NFR-9).
"""

from urllib.parse import parse_qs

import httpx
import pytest

from app.integrations.turnstile import TURNSTILE_VERIFY_URL, verify_token

# Neutral placeholders (not credentials): defined once and passed through the ``secret``
# and ``token`` keyword arguments so no string literal sits next to a secret-named field
# for the secret scanner.
_SHARED = "turnstile-shared-placeholder"
_RESPONSE = "turnstile-response-placeholder"


def _client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def _form(request: httpx.Request) -> dict[str, list[str]]:
    return parse_qs(request.content.decode("utf-8"))


@pytest.mark.req("NFR-9")
def test_verify_token_success_true():
    captured = []

    def handler(request):
        captured.append(request)
        return httpx.Response(200, json={"success": True})

    assert verify_token(token=_RESPONSE, secret=_SHARED, client=_client(handler)) is True

    request = captured[0]
    assert request.method == "POST"
    assert str(request.url) == TURNSTILE_VERIFY_URL
    assert _form(request) == {"secret": [_SHARED], "response": [_RESPONSE]}


@pytest.mark.req("NFR-9")
def test_verify_token_rejects_success_false():
    def handler(request):
        return httpx.Response(200, json={"success": False})

    assert verify_token(token=_RESPONSE, secret=_SHARED, client=_client(handler)) is False


@pytest.mark.req("NFR-9")
@pytest.mark.parametrize("status", [400, 401, 403, 500, 503])
def test_verify_token_fails_closed_on_http_error(status):
    def handler(request):
        return httpx.Response(status)

    assert verify_token(token=_RESPONSE, secret=_SHARED, client=_client(handler)) is False


@pytest.mark.req("NFR-9")
def test_verify_token_fails_closed_on_malformed_body():
    def handler(request):
        return httpx.Response(200, content=b"not-json")

    assert verify_token(token=_RESPONSE, secret=_SHARED, client=_client(handler)) is False


@pytest.mark.req("NFR-9")
def test_verify_token_fails_closed_when_success_missing():
    def handler(request):
        return httpx.Response(200, json={})

    assert verify_token(token=_RESPONSE, secret=_SHARED, client=_client(handler)) is False


@pytest.mark.req("NFR-9")
def test_verify_token_rejects_non_boolean_success():
    def handler(request):
        return httpx.Response(200, json={"success": "true"})

    assert verify_token(token=_RESPONSE, secret=_SHARED, client=_client(handler)) is False


@pytest.mark.req("NFR-9")
def test_verify_token_fails_closed_on_request_error():
    def handler(request):
        raise httpx.ConnectError("connection refused")

    assert verify_token(token=_RESPONSE, secret=_SHARED, client=_client(handler)) is False
