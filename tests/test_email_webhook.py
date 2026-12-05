"""Delivery/bounce webhook (S4) — signature verify, apply_delivery_event and the route.

AC5 (R-INT-12 / P4): ``POST /email/webhook`` rejects a missing or invalid signature with
``401``; a bounce marks the email_log row ``Failed`` and keeps the original ``trace_id``; a
delivery leaves the row ``Sent``.

AC6 (P-ADR-007): unknown ``trace_id`` → ``404``; a duplicate event → ``200`` (idempotent);
the webhook's log line records the original trace id under a fresh request trace.

Also the service step-interface ``apply_delivery_event`` (``"applied"|"duplicate"|"unknown"``),
exercised against the migrated schema.
"""

import hashlib
import hmac
import json
import logging
from datetime import UTC, datetime, timedelta

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.canonical import EmailLogStatus, EmailLogType
from app.config import Settings
from app.main import create_app
from app.mapping.email_service import EmailDeliveryEvent, EmailDeliveryStatus
from app.repository import email_log, tables
from app.service import email as email_service

# Placeholder signing material, stored once under a neutral name so no secret-shaped literal
# sits next to the ``email_webhook_signing_secret`` field.
_SIGN_MATERIAL = "sign-material-value"

TRACE_ORIGINAL = "0af7651916cd43dd8448eb211c80319c"  # pragma: allowlist secret
TRACE_OTHER = "4bf92f3577b34da6a3ce929d0e0e4736"  # pragma: allowlist secret

NOW = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)
SCHEDULED = datetime(2026, 1, 20, 9, 0, tzinfo=UTC)


@pytest.fixture(autouse=True)
def _clean_email_log(applied_migrations):
    """Empty the email_log table before each test (global queries need isolation)."""
    with sa.create_engine(applied_migrations).connect() as conn:
        with conn.begin():
            conn.execute(sa.delete(tables.email_log))
    yield


def _settings(database_url: str) -> Settings:
    return Settings(
        database_url=database_url,
        email_webhook_signing_secret=SecretStr(_SIGN_MATERIAL),
    )


def _sign(body: bytes, secret: str = _SIGN_MATERIAL) -> str:
    return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def _post(client, event: dict):
    """POST ``/email/webhook`` with a correct signature over the exact raw body."""
    body = json.dumps(event).encode()
    return client.post(
        "/email/webhook",
        content=body,
        headers={
            "Content-Type": "application/json",
            "X-Email-Signature": _sign(body),
        },
    )


def _seed_sent(
    url: str,
    *,
    trace_id: str = TRACE_ORIGINAL,
    recipient: str = "jane@example.com",
    reference: str = "APT-0001",
    scheduled_time=SCHEDULED,
):
    return email_log.record_sent(
        url,
        type=EmailLogType.CONFIRMATION,
        appointment_reference=reference,
        recipient=recipient,
        scheduled_time=scheduled_time,
        trace_id=trace_id,
        now=NOW,
    )


@pytest.mark.req("P4")
def test_ac5_invalid_signature_401(applied_migrations):
    with TestClient(create_app(_settings(applied_migrations))) as client:
        body = json.dumps({"trace_id": TRACE_ORIGINAL, "type": "delivered"}).encode()
        response = client.post(
            "/email/webhook",
            content=body,
            headers={
                "Content-Type": "application/json",
                "X-Email-Signature": "not-a-valid-signature",
            },
        )

    assert response.status_code == 401
    assert response.headers["content-type"].startswith("application/problem+json")


@pytest.mark.req("P4")
def test_ac5_missing_signature_401(applied_migrations):
    with TestClient(create_app(_settings(applied_migrations))) as client:
        body = json.dumps({"trace_id": TRACE_ORIGINAL, "type": "delivered"}).encode()
        response = client.post(
            "/email/webhook",
            content=body,
            headers={"Content-Type": "application/json"},
        )

    assert response.status_code == 401
    assert response.headers["content-type"].startswith("application/problem+json")


@pytest.mark.req("P4")
def test_unset_secret_fails_closed_rejects_empty_key_signed_request(applied_migrations, caplog):
    # With no signing secret configured the webhook must fail closed: even a request that
    # is a valid HMAC under an empty key is rejected (401) and logged, never authenticated.
    with TestClient(create_app(Settings(database_url=applied_migrations))) as client:
        with caplog.at_level(logging.ERROR):
            body = json.dumps({"trace_id": TRACE_ORIGINAL, "type": "delivered"}).encode()
            response = client.post(
                "/email/webhook",
                content=body,
                headers={
                    "Content-Type": "application/json",
                    "X-Email-Signature": _sign(body, secret=""),
                },
            )

    assert response.status_code == 401
    assert response.headers["content-type"].startswith("application/problem+json")
    assert any("no signing secret configured" in record.getMessage() for record in caplog.records)


@pytest.mark.req("P4")
def test_ac5_bounce_marks_failed_and_keeps_trace_id(applied_migrations):
    row = _seed_sent(applied_migrations)

    with TestClient(create_app(_settings(applied_migrations))) as client:
        response = _post(
            client,
            {
                "trace_id": TRACE_ORIGINAL,
                "type": "bounced",
                "recipient": "jane@example.com",
            },
        )

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}

    rows = email_log.find_by_trace_id(applied_migrations, TRACE_ORIGINAL)
    assert len(rows) == 1
    assert rows[0].id == row.id
    assert rows[0].status == EmailLogStatus.FAILED
    # The original trace id is preserved, linking the bounce to the booking that caused it.
    assert rows[0].trace_id == TRACE_ORIGINAL


@pytest.mark.req("P4")
def test_ac5_delivery_leaves_sent(applied_migrations):
    _seed_sent(applied_migrations)

    with TestClient(create_app(_settings(applied_migrations))) as client:
        response = _post(
            client,
            {
                "trace_id": TRACE_ORIGINAL,
                "type": "delivered",
                "recipient": "jane@example.com",
            },
        )

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    rows = email_log.find_by_trace_id(applied_migrations, TRACE_ORIGINAL)
    assert len(rows) == 1
    assert rows[0].status == EmailLogStatus.SENT


@pytest.mark.req("P-ADR-007")
def test_ac6_unknown_trace_id_404(applied_migrations):
    with TestClient(create_app(_settings(applied_migrations))) as client:
        response = _post(client, {"trace_id": "unknown-trace-id", "type": "delivered"})

    assert response.status_code == 404


@pytest.mark.req("P-ADR-007")
def test_ac6_duplicate_event_200(applied_migrations):
    _seed_sent(applied_migrations)
    event = {"trace_id": TRACE_ORIGINAL, "type": "bounced", "recipient": "jane@example.com"}

    with TestClient(create_app(_settings(applied_migrations))) as client:
        first = _post(client, event)
        second = _post(client, event)

    assert first.status_code == 200
    assert second.status_code == 200
    # Still exactly one row, still Failed: the second event was an idempotent no-op.
    rows = email_log.find_by_trace_id(applied_migrations, TRACE_ORIGINAL)
    assert len(rows) == 1
    assert rows[0].status == EmailLogStatus.FAILED


@pytest.mark.req("P4")
def test_ac6_malformed_event_missing_trace_id_422(applied_migrations):
    with TestClient(create_app(_settings(applied_migrations))) as client:
        response = _post(client, {"type": "delivered"})

    assert response.status_code == 422


@pytest.mark.req("P4")
def test_ac6_unknown_type_422(applied_migrations):
    with TestClient(create_app(_settings(applied_migrations))) as client:
        response = _post(client, {"trace_id": TRACE_ORIGINAL, "type": "opened"})

    assert response.status_code == 422


@pytest.mark.req("P4")
def test_malformed_json_body_400(applied_migrations):
    body = b"{not valid json"
    with TestClient(create_app(_settings(applied_migrations))) as client:
        response = client.post(
            "/email/webhook",
            content=body,
            headers={
                "Content-Type": "application/json",
                "X-Email-Signature": _sign(body),
            },
        )

    assert response.status_code == 400
    assert response.headers["content-type"].startswith("application/problem+json")


@pytest.mark.req("P4")
def test_non_object_json_body_400(applied_migrations):
    body = json.dumps(["trace_id", "type"]).encode()
    with TestClient(create_app(_settings(applied_migrations))) as client:
        response = client.post(
            "/email/webhook",
            content=body,
            headers={
                "Content-Type": "application/json",
                "X-Email-Signature": _sign(body),
            },
        )

    assert response.status_code == 400
    assert response.headers["content-type"].startswith("application/problem+json")


@pytest.mark.req("P-ADR-007")
def test_ac6_original_trace_id_logged(applied_migrations, caplog):
    caplog.set_level(logging.INFO)
    _seed_sent(applied_migrations)

    with TestClient(create_app(_settings(applied_migrations))) as client:
        response = _post(
            client,
            {
                "trace_id": TRACE_ORIGINAL,
                "type": "delivered",
                "recipient": "jane@example.com",
            },
        )

    # The request itself ran under a fresh trace (no inbound traceparent), distinct from the
    # original trace the event carries back.
    fresh_trace_id = response.headers["traceparent"].split("-")[1]
    assert fresh_trace_id != TRACE_ORIGINAL

    logged_original = [
        record for record in caplog.records if getattr(record, "trace_id", None) == TRACE_ORIGINAL
    ]
    assert logged_original, "the webhook must log the original trace id"


def test_s4_apply_delivery_event_delivery_no_change(applied_migrations):
    _seed_sent(applied_migrations)
    event = EmailDeliveryEvent(
        trace_id=TRACE_ORIGINAL,
        status=EmailDeliveryStatus.DELIVERED,
        recipient="jane@example.com",
    )

    assert email_service.apply_delivery_event(applied_migrations, event) == "applied"
    rows = email_log.find_by_trace_id(applied_migrations, TRACE_ORIGINAL)
    assert rows[0].status == EmailLogStatus.SENT


def test_s4_apply_delivery_event_bounce_applied(applied_migrations):
    _seed_sent(applied_migrations)
    event = EmailDeliveryEvent(
        trace_id=TRACE_ORIGINAL,
        status=EmailDeliveryStatus.BOUNCED,
        recipient="jane@example.com",
    )

    assert email_service.apply_delivery_event(applied_migrations, event) == "applied"
    rows = email_log.find_by_trace_id(applied_migrations, TRACE_ORIGINAL)
    assert rows[0].status == EmailLogStatus.FAILED


def test_s4_apply_delivery_event_bounce_duplicate_when_already_failed(applied_migrations):
    row = _seed_sent(applied_migrations)
    email_log.mark_bounced(applied_migrations, row.id)

    event = EmailDeliveryEvent(
        trace_id=TRACE_ORIGINAL,
        status=EmailDeliveryStatus.BOUNCED,
        recipient="jane@example.com",
    )
    assert email_service.apply_delivery_event(applied_migrations, event) == "duplicate"


def test_s4_apply_delivery_event_unknown(applied_migrations):
    event = EmailDeliveryEvent(trace_id="missing-trace", status=EmailDeliveryStatus.DELIVERED)
    assert email_service.apply_delivery_event(applied_migrations, event) == "unknown"


def test_s4_apply_delivery_event_prefers_matching_recipient(applied_migrations):
    # trace_id is not unique across emails (a booking also enqueues Google), so the service
    # disambiguates by recipient.
    _seed_sent(applied_migrations, recipient="jane@example.com", reference="APT-0001")
    _seed_sent(
        applied_migrations,
        recipient="bob@example.com",
        reference="APT-0002",
        scheduled_time=SCHEDULED + timedelta(days=1),
    )

    event = EmailDeliveryEvent(
        trace_id=TRACE_ORIGINAL,
        status=EmailDeliveryStatus.BOUNCED,
        recipient="bob@example.com",
    )
    assert email_service.apply_delivery_event(applied_migrations, event) == "applied"

    rows = {
        row.recipient: row for row in email_log.find_by_trace_id(applied_migrations, TRACE_ORIGINAL)
    }
    assert rows["bob@example.com"].status == EmailLogStatus.FAILED
    assert rows["jane@example.com"].status == EmailLogStatus.SENT


def test_s4_apply_delivery_event_recipient_no_match_unknown(applied_migrations):
    # A bounce whose recipient matches no row under the trace id must not be applied to an
    # unrelated row (rows[0]): report "unknown" and leave every row unchanged.
    _seed_sent(applied_migrations, recipient="jane@example.com")
    event = EmailDeliveryEvent(
        trace_id=TRACE_ORIGINAL,
        status=EmailDeliveryStatus.BOUNCED,
        recipient="nobody@example.com",
    )

    assert email_service.apply_delivery_event(applied_migrations, event) == "unknown"
    rows = email_log.find_by_trace_id(applied_migrations, TRACE_ORIGINAL)
    assert len(rows) == 1
    assert rows[0].status == EmailLogStatus.SENT
