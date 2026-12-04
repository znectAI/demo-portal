"""Tests for ``app/observability.py`` and the trace wiring in ``app/main.py``.

Covers P-ADR-007 (traceparent accepted / new trace / echoed response, the
trace-id context variable), NFR-10 (one JSON line per request with the required
fields), ADR-002 (email/phone masked in every log line) and P-ADR-006 (an
unhandled exception is a ``500 problem+json`` carrying only ``traceId``).
"""

import json
import logging
import re
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.observability import JsonFormatter, current_trace_id, mask_pii, new_trace

HEX32 = re.compile(r"^[0-9a-f]{32}$")
HEX16 = re.compile(r"^[0-9a-f]{16}$")
TRACEPARENT = re.compile(r"^00-[0-9a-f]{32}-[0-9a-f]{16}-01$")


def _client() -> TestClient:
    return TestClient(create_app(Settings()))


def _trace_id_from(header: str) -> str:
    return header.split("-")[1]


def _span_id_from(header: str) -> str:
    return header.split("-")[2]


def _assert_utc_iso8601(value: str) -> None:
    parsed = datetime.fromisoformat(value)
    assert parsed.tzinfo is not None
    assert parsed.utcoffset().total_seconds() == 0


@pytest.mark.req("P-ADR-007")
def test_valid_traceparent_is_reused():
    trace_id = "0af7651916cd43dd8448eb211c80319c"
    span_id = "b7ad6b7169203331"
    incoming = f"00-{trace_id}-{span_id}-01"

    with _client() as client:
        response = client.get("/health/live", headers={"traceparent": incoming})

    assert response.status_code == 200
    # Same trace id and span id, sampled flag ``01``.
    assert response.headers["traceparent"] == f"00-{trace_id}-{span_id}-01"


@pytest.mark.req("P-ADR-007")
def test_response_echoes_traceparent():
    trace_id = "4bf92f3577b34da6a3ce929d0e0e4736"
    span_id = "00f067aa0ba902b7"

    with _client() as client:
        response = client.get(
            "/health/live",
            headers={"traceparent": f"00-{trace_id}-{span_id}-01"},
        )

    echoed = response.headers["traceparent"]
    assert TRACEPARENT.fullmatch(echoed)
    assert _trace_id_from(echoed) == trace_id
    assert _span_id_from(echoed) == span_id
    assert echoed.endswith("-01")


@pytest.mark.req("P-ADR-007")
@pytest.mark.parametrize(
    "invalid",
    [
        "zz-0af7651916cd43dd8448eb211c80319c-b7ad6b7169203331-01",  # bad version
        "00-0af76519-b7ad6b7169203331-01",  # trace id too short
        "00-00000000000000000000000000000000-b7ad6b7169203331-01",  # all-zero trace id
        "not-a-traceparent",
    ],
)
def test_invalid_traceparent_starts_new_trace(invalid):
    with _client() as client:
        response = client.get("/health/live", headers={"traceparent": invalid})

    echoed = response.headers["traceparent"]
    # A fresh, well-formed trace replaces the invalid inbound value.
    assert TRACEPARENT.fullmatch(echoed)
    assert HEX32.fullmatch(_trace_id_from(echoed))
    assert HEX16.fullmatch(_span_id_from(echoed))
    assert invalid not in echoed


@pytest.mark.req("P-ADR-007")
def test_missing_traceparent_starts_new_trace():
    with _client() as client:
        first = client.get("/health/live").headers["traceparent"]
        second = client.get("/health/live").headers["traceparent"]

    assert TRACEPARENT.fullmatch(first)
    assert TRACEPARENT.fullmatch(second)
    # Every request without an inbound trace starts its own fresh 32-hex trace.
    assert HEX32.fullmatch(_trace_id_from(first))
    assert HEX32.fullmatch(_trace_id_from(second))
    assert _trace_id_from(first) != _trace_id_from(second)


@pytest.mark.req("P-ADR-007")
def test_new_trace_generates_32_hex_id():
    first = new_trace()
    second = new_trace()
    assert HEX32.fullmatch(first)
    assert HEX32.fullmatch(second)
    assert first != second


@pytest.mark.req("P-ADR-007")
def test_current_trace_id_round_trip():
    fresh = new_trace()
    assert current_trace_id() == fresh
    assert HEX32.fullmatch(current_trace_id())


@pytest.mark.req("NFR-10")
def test_json_formatter_emits_one_json_line():
    formatter = JsonFormatter()
    record = logging.LogRecord(
        name="app",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="request handled",
        args=(),
        exc_info=None,
    )
    record.trace_id = "0af7651916cd43dd8448eb211c80319c"
    record.layer = "api"
    record.event = "request"
    record.route = "/health/live"
    record.status = 200
    record.ms = 3

    data = json.loads(formatter.format(record))

    assert set(data) >= {
        "time",
        "level",
        "trace_id",
        "layer",
        "event",
        "message",
        "route",
        "status",
        "ms",
    }
    assert data["level"] == "info"
    assert data["layer"] == "api"
    assert data["event"] == "request"
    assert data["trace_id"] == "0af7651916cd43dd8448eb211c80319c"
    assert data["route"] == "/health/live"
    assert data["status"] == 200
    assert data["ms"] == 3
    assert isinstance(data["message"], str) and data["message"]
    _assert_utc_iso8601(data["time"])


@pytest.mark.req("NFR-10")
def test_one_json_log_line_per_request(caplog):
    caplog.set_level(logging.INFO)
    caplog.handler.setFormatter(JsonFormatter())

    with _client() as client:
        response = client.get("/health/live")

    echo_trace_id = _trace_id_from(response.headers["traceparent"])

    request_lines = []
    for raw in caplog.text.splitlines():
        raw = raw.strip()
        if not raw:
            continue
        record = json.loads(raw)
        if record.get("event") == "request" and record.get("layer") == "api":
            request_lines.append(record)

    # Exactly one ``info`` request line per request, health included.
    assert len(request_lines) == 1
    line = request_lines[0]
    assert set(line) >= {
        "time",
        "level",
        "trace_id",
        "layer",
        "event",
        "message",
        "route",
        "status",
        "ms",
    }
    assert line["level"] == "info"
    assert line["layer"] == "api"
    assert line["event"] == "request"
    assert line["route"] == "/health/live"
    assert line["status"] == 200
    assert isinstance(line["ms"], (int, float)) and line["ms"] >= 0
    assert line["trace_id"] == echo_trace_id
    assert isinstance(line["message"], str) and line["message"]
    _assert_utc_iso8601(line["time"])


@pytest.mark.req("ADR-002")
def test_mask_pii():
    assert mask_pii("jane@example.com") == "***@***"
    assert mask_pii("07123456789") == "***"

    email = mask_pii("contact jane@example.com now")
    assert "jane@example.com" not in email
    assert "***@***" in email

    phone = mask_pii("call 07123456789 please")
    assert "07123456789" not in phone
    assert "***" in phone

    both = mask_pii("jane@example.com / 07123456789")
    assert "jane@example.com" not in both
    assert "07123456789" not in both


@pytest.mark.req("ADR-002")
def test_log_line_masks_pii():
    formatter = JsonFormatter()
    record = logging.LogRecord(
        name="app",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="booking for jane@example.com phone 07123456789",
        args=(),
        exc_info=None,
    )
    record.trace_id = "0af7651916cd43dd8448eb211c80319c"
    record.layer = "api"
    record.event = "request"

    data = json.loads(formatter.format(record))

    assert "jane@example.com" not in data["message"]
    assert "07123456789" not in data["message"]


@pytest.mark.req("ADR-002")
def test_formatter_masks_route_pii():
    # ADR-002 masks every free-text field, not only ``message`` — an email (or
    # phone) can sit in the request path and must not reach the log.
    formatter = JsonFormatter()
    record = logging.LogRecord(
        name="app",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="request handled",
        args=(),
        exc_info=None,
    )
    record.trace_id = "0af7651916cd43dd8448eb211c80319c"
    record.layer = "api"
    record.event = "request"
    record.route = "/users/jane@example.com/call/07123456789"

    data = json.loads(formatter.format(record))

    assert "jane@example.com" not in data["route"]
    assert "07123456789" not in data["route"]
    assert "***@***" in data["route"]
    assert "***" in data["route"]


@pytest.mark.req("P-ADR-006")
def test_unhandled_exception_is_500_traceid_only():
    app = create_app(Settings())

    def explode() -> None:
        raise RuntimeError("boom: internal detail that must not leak")

    app.add_api_route("/boom", explode, methods=["GET"])

    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get("/boom")

    assert response.status_code == 500
    assert response.headers["content-type"].startswith("application/problem+json")

    body = response.json()
    assert set(body) == {"traceId"}
    assert HEX32.fullmatch(body["traceId"])
    assert "boom" not in response.text
    assert "Traceback" not in response.text


@pytest.mark.req("P-ADR-007")
def test_unhandled_exception_logs_error_line(caplog):
    caplog.set_level(logging.INFO)
    caplog.handler.setFormatter(JsonFormatter())

    app = create_app(Settings())

    def explode() -> None:
        raise RuntimeError("boom: internal detail that must not leak")

    app.add_api_route("/boom", explode, methods=["GET"])

    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get("/boom")

    trace_id = response.json()["traceId"]

    error_lines = []
    for raw in caplog.text.splitlines():
        raw = raw.strip()
        if not raw:
            continue
        record = json.loads(raw)
        if record.get("event") == "error":
            error_lines.append(record)

    # One error-level line, under the request's trace id, with type/message/traceback.
    assert len(error_lines) == 1
    line = error_lines[0]
    assert line["level"] == "error"
    assert line["layer"] == "api"
    assert line["trace_id"] == trace_id
    assert line["error"]["type"] == "RuntimeError"
    assert "boom" in line["error"]["message"]
    assert "Traceback" in line["error"]["traceback"]
    assert "RuntimeError" in line["error"]["traceback"]
