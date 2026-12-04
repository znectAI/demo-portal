"""Observability: the request trace id and one-JSON-line logging (X1, P-ADR-007).

The api middleware binds a W3C trace id to a ``contextvars.ContextVar`` for the
request; every layer logs under it and the repository/jobs restore it where the
trace crosses an interface. This module is the single place the other layers
import for that: the trace context variable, the ``current_trace_id`` and
``new_trace`` helpers, the ``mask_pii`` helper (ADR-002), and the
``JsonFormatter`` that writes one JSON object per line with ``time`` (UTC),
``level``, ``trace_id``, ``layer``, ``event`` and ``message`` (plus the request
fields ``route``, ``status`` and ``ms`` when present).
"""

import json
import logging
import re
import secrets
from contextvars import ContextVar
from datetime import UTC, datetime

# ADR-002: a customer email address and a phone-like run of digits.
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
_PHONE_RE = re.compile(r"\d{7,}")

_trace_id: ContextVar[str] = ContextVar("trace_id", default="")


def current_trace_id() -> str:
    """Return the trace id bound to the current request (or job run)."""
    return _trace_id.get()


def new_trace(trace_id: str | None = None) -> str:
    """Start a trace in the current context.

    Binds ``trace_id`` — or a fresh 32-hex id when none is given — and returns
    it, so the api can adopt a valid inbound ``traceparent`` trace and jobs can
    start a trace per run.
    """
    if trace_id is None:
        trace_id = secrets.token_hex(16)
    _trace_id.set(trace_id)
    return trace_id


def mask_pii(text: str) -> str:
    """Mask customer email addresses and phone numbers in ``text`` (ADR-002)."""
    masked = _EMAIL_RE.sub("***@***", text)
    return _PHONE_RE.sub("***", masked)


class JsonFormatter(logging.Formatter):
    """A ``logging.Formatter`` emitting one JSON object per line (X1)."""

    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, object] = {
            "time": datetime.now(UTC).isoformat(),
            "level": record.levelname.lower(),
            "trace_id": getattr(record, "trace_id", "") or current_trace_id(),
            "layer": getattr(record, "layer", None),
            "event": getattr(record, "event", None),
            "message": mask_pii(record.getMessage()),
        }
        route = getattr(record, "route", None)
        if route is not None:
            # ADR-002: the route is free text — a customer email can sit in the path.
            entry["route"] = mask_pii(str(route))
        for field in ("status", "ms"):
            value = getattr(record, field, None)
            if value is not None:
                entry[field] = value
        if record.exc_info:
            exc_type, exc_value, _ = record.exc_info
            entry["error"] = {
                "type": exc_type.__name__,
                "message": mask_pii(str(exc_value)),
                "traceback": mask_pii(self.formatException(record.exc_info)),
            }
        return json.dumps(entry)
