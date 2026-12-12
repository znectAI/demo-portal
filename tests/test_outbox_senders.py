"""Sender contract (S3) — the P3 error types and the ``Sender`` protocol.

The integrations layer exposes its own error types (P-ADR-006): ``IntegrationError``
with ``TemporaryFailure`` (retryable, P-ADR-004's ``Unavailable``) and
``PermanentFailure`` (terminal, P-ADR-004's ``Rejected``). A sender is any object
whose ``send`` delivers a payload under a stable idempotency key and trace id and
returns ``None``.
"""

import inspect
from typing import Any, Protocol

import pytest

from app.integrations import senders


def test_integration_error_hierarchy():
    """S3: the three error classes import and form one hierarchy."""
    assert issubclass(senders.IntegrationError, Exception)
    assert issubclass(senders.TemporaryFailure, senders.IntegrationError)
    assert issubclass(senders.PermanentFailure, senders.IntegrationError)

    # Distinct types, so a dispatcher can tell retry from terminal apart.
    assert senders.TemporaryFailure is not senders.PermanentFailure
    assert senders.TemporaryFailure is not senders.IntegrationError
    assert senders.PermanentFailure is not senders.IntegrationError


def test_failure_types_are_distinguishable():
    """S3: a fake sender raising TemporaryFailure vs PermanentFailure is told apart."""

    class _FailsTemporarily:
        def send(self, *, payload, idempotency_key, trace_id):
            raise senders.TemporaryFailure("upstream 5xx")

    class _FailsPermanently:
        def send(self, *, payload, idempotency_key, trace_id):
            raise senders.PermanentFailure("rejected 4xx")

    with pytest.raises(senders.TemporaryFailure) as temp:
        _FailsTemporarily().send(payload={}, idempotency_key="k", trace_id="t")
    assert not isinstance(temp.value, senders.PermanentFailure)

    with pytest.raises(senders.PermanentFailure) as permanent:
        _FailsPermanently().send(payload={}, idempotency_key="k", trace_id="t")
    assert not isinstance(permanent.value, senders.TemporaryFailure)


def test_sender_protocol_shape():
    """S3: Sender is a Protocol with keyword-only payload/idempotency_key/trace_id."""
    assert issubclass(senders.Sender, Protocol)

    signature = inspect.signature(senders.Sender.send)
    params = list(signature.parameters.values())
    assert params[0].name == "self"
    assert [param.name for param in params[1:]] == ["payload", "idempotency_key", "trace_id"]
    assert all(param.kind == inspect.Parameter.KEYWORD_ONLY for param in params[1:])
    # ``-> Any`` (widened from ``-> None`` by S-011 so a sender can hand the sync
    # handler the partner reference it created); the annotation may be the bare type or
    # its string form under ``from __future__ import annotations``.
    assert signature.return_annotation in (Any, "Any")
