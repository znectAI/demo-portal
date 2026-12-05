"""Email sender (S3) — EmailServiceSender and EMAIL_CHANNEL via httpx.MockTransport.

AC3 (P3): the sender POSTs to ``{base_url}/email`` under the API key, a stable
``Idempotency-Key`` and the row's ``X-Trace-Id``; 2xx → ``None``, timeout/5xx/connection →
``TemporaryFailure``, 4xx → ``PermanentFailure``, and a payload missing its envelope fields
→ ``PermanentFailure`` (before any HTTP call).

AC4 (R-INT-14): ``test_attempt_is_logged`` — a successful send writes the email_log row
(Sent, attempts, trace_id) and a later failed send upserts the same row (Failed, attempts
+1); one row per email.

The sender records the email log, so it needs the database URL as well as the API key and
base URL (``record_sent``/``record_failed`` take ``database_url``). ``client`` is injected
so the wire contract is faked with ``httpx.MockTransport``.
"""

import json

import httpx
import pytest
import sqlalchemy as sa
from app.integrations.email_service import EMAIL_CHANNEL, EmailServiceSender

from app.canonical import EmailLogStatus
from app.integrations import senders
from app.repository import tables

# Placeholder, not a credential: a neutral constant keeps a literal away from a keyword-named
# field (``api_key=``) for the secret scanner.
_AUTH_MATERIAL = "auth-material-value"

BASE_URL = "https://email.example.com"
SCHEDULED_ISO = "2026-12-01T09:00:00Z"
TRACE_ID = "0af7651916cd43dd8448eb211c80319c"  # pragma: allowlist secret


@pytest.fixture(autouse=True)
def _clean_email_log(applied_migrations):
    """Empty the email_log table before each test (global queries need isolation)."""
    with sa.create_engine(applied_migrations).connect() as conn:
        with conn.begin():
            conn.execute(sa.delete(tables.email_log))
    yield


def _envelope(**overrides) -> dict:
    """A valid outbox payload envelope (type/reference/recipient/scheduled_time/email)."""
    payload = {
        "type": "confirmation",
        "appointment_reference": "APT-0001",
        "recipient": "jane@example.com",
        "scheduled_time": SCHEDULED_ISO,
        "email": {"to": "jane@example.com", "subject": "Your appointment is confirmed"},
    }
    payload.update(overrides)
    return payload


def _sender(url: str, transport_handler) -> EmailServiceSender:
    """An EmailServiceSender with the HTTP layer faked by ``httpx.MockTransport``."""
    client = httpx.Client(transport=httpx.MockTransport(transport_handler))
    return EmailServiceSender(
        api_key=_AUTH_MATERIAL,
        base_url=BASE_URL,
        database_url=url,
        client=client,
    )


def _email_log_rows(url: str) -> list[dict]:
    with sa.create_engine(url).connect() as conn:
        return [dict(row) for row in conn.execute(sa.select(tables.email_log)).mappings()]


@pytest.mark.req("P3")
def test_ac3_email_channel_constant():
    assert EMAIL_CHANNEL == "email"


@pytest.mark.req("P3")
def test_ac3_send_success_returns_none(applied_migrations):
    captured = []

    def handler(request):
        captured.append(request)
        return httpx.Response(200)

    sender = _sender(applied_migrations, handler)
    result = sender.send(payload=_envelope(), idempotency_key="APT-0001", trace_id=TRACE_ID)

    assert result is None
    assert len(captured) == 1


@pytest.mark.req("P3")
def test_ac3_send_headers_and_body(applied_migrations):
    captured = []

    def handler(request):
        captured.append(request)
        return httpx.Response(200)

    _sender(applied_migrations, handler).send(
        payload=_envelope(), idempotency_key="APT-0001", trace_id=TRACE_ID
    )

    request = captured[0]
    assert request.method == "POST"
    assert str(request.url) == f"{BASE_URL}/email"
    assert request.headers["authorization"] == f"Bearer {_AUTH_MATERIAL}"
    assert request.headers["idempotency-key"] == "APT-0001"
    assert request.headers["x-trace-id"] == TRACE_ID
    # The wire body is the mapped ``email`` object, not the whole envelope.
    assert json.loads(request.content) == _envelope()["email"]


@pytest.mark.req("P3")
def test_ac3_retryable_failure_on_5xx(applied_migrations):
    def handler(request):
        return httpx.Response(503)

    sender = _sender(applied_migrations, handler)
    with pytest.raises(senders.TemporaryFailure):
        sender.send(payload=_envelope(), idempotency_key="APT-0001", trace_id=TRACE_ID)


@pytest.mark.req("P3")
def test_ac3_retryable_failure_on_timeout(applied_migrations):
    def handler(request):
        raise httpx.TimeoutException("timed out")

    sender = _sender(applied_migrations, handler)
    with pytest.raises(senders.TemporaryFailure):
        sender.send(payload=_envelope(), idempotency_key="APT-0001", trace_id=TRACE_ID)


@pytest.mark.req("P3")
def test_ac3_retryable_failure_on_connection_error(applied_migrations):
    def handler(request):
        raise httpx.ConnectError("no route to host")

    sender = _sender(applied_migrations, handler)
    with pytest.raises(senders.TemporaryFailure):
        sender.send(payload=_envelope(), idempotency_key="APT-0001", trace_id=TRACE_ID)


@pytest.mark.req("P3")
def test_ac3_permanent_failure_on_4xx(applied_migrations):
    def handler(request):
        return httpx.Response(422)

    sender = _sender(applied_migrations, handler)
    with pytest.raises(senders.PermanentFailure):
        sender.send(payload=_envelope(), idempotency_key="APT-0001", trace_id=TRACE_ID)


@pytest.mark.req("P3")
@pytest.mark.parametrize(
    "payload",
    [
        {"type": "confirmation"},  # no email body
        {"email": {}},  # no type/recipient/scheduled_time
        {},
    ],
)
def test_ac3_missing_envelope_fields_permanent_failure(applied_migrations, payload):
    called = []

    def handler(request):
        called.append(request)
        return httpx.Response(200)

    sender = _sender(applied_migrations, handler)
    with pytest.raises(senders.PermanentFailure):
        sender.send(payload=payload, idempotency_key="APT-0001", trace_id=TRACE_ID)

    assert called == []  # rejected before any HTTP call


@pytest.mark.req("R-INT-14")
def test_ac4_attempt_is_logged(applied_migrations):
    def handler(request):
        return httpx.Response(200)

    sender = _sender(applied_migrations, handler)
    sender.send(payload=_envelope(), idempotency_key="APT-0001", trace_id=TRACE_ID)

    rows = _email_log_rows(applied_migrations)
    assert len(rows) == 1
    assert rows[0]["status"] == EmailLogStatus.SENT
    assert rows[0]["attempts"] == 1
    assert rows[0]["trace_id"] == TRACE_ID
    assert rows[0]["recipient"] == "jane@example.com"
    assert rows[0]["type"] == "confirmation"
    assert rows[0]["appointment_reference"] == "APT-0001"


@pytest.mark.req("R-INT-14")
def test_ac4_attempt_increments_then_fails(applied_migrations):
    def ok(request):
        return httpx.Response(200)

    _sender(applied_migrations, ok).send(
        payload=_envelope(), idempotency_key="APT-0001", trace_id=TRACE_ID
    )

    def fail(request):
        return httpx.Response(500)

    with pytest.raises(senders.TemporaryFailure):
        _sender(applied_migrations, fail).send(
            payload=_envelope(), idempotency_key="APT-0001", trace_id=TRACE_ID
        )

    rows = _email_log_rows(applied_migrations)
    assert len(rows) == 1  # one row per email, upserted across attempts
    assert rows[0]["attempts"] == 2
    assert rows[0]["status"] == EmailLogStatus.FAILED
    assert rows[0]["trace_id"] == TRACE_ID
