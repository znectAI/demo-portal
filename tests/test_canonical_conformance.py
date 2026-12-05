"""Conformance of ``app.canonical`` against ``specs/architecture/model/canonical.yaml``.

P-ADR-002 (the canonical model is the single internal model, expressed there as JSON
Schema) requires the Pydantic models to expose exactly the field names and required sets
of canonical.yaml, and the enums to expose exactly the inline ``enum`` value lists. These
tests read the spec (never a duplicate of it) so that a spec change is a failing test
until ``app.canonical`` catches up.
"""

from enum import Enum
from pathlib import Path

import pytest
import yaml
from pydantic import BaseModel

import app.canonical

_ROOT = Path(__file__).resolve().parent.parent
_CANONICAL_YAML = _ROOT / "specs" / "architecture" / "model" / "canonical.yaml"

# The six entities canonical.yaml defines, in the order the plan lists them.
MODELS = [
    "Appointment",
    "EmailLog",
    "Settings",
    "OwnerAccount",
    "GoogleConnection",
    "AuditLog",
]

# Each inline enum is a property of one of those entities; the plan fixes the class name.
ENUM_FIELDS = {
    "AppointmentStatus": ("Appointment", "status"),
    "ReminderChoice": ("Appointment", "reminder_choice"),
    "ReminderStatus": ("Appointment", "reminder_status"),
    "GoogleSyncStatus": ("Appointment", "google_sync_status"),
    "EmailLogType": ("EmailLog", "type"),
    "EmailLogStatus": ("EmailLog", "status"),
    "GoogleConnectionStatus": ("GoogleConnection", "connection_status"),
    "AuditEventType": ("AuditLog", "event_type"),
}


def _canonical() -> dict:
    return yaml.safe_load(_CANONICAL_YAML.read_text())


@pytest.mark.req("P-ADR-002")
def test_models_mirror_canonical_fields_and_required():
    spec = _canonical()["$defs"]

    for name in MODELS:
        cls = getattr(app.canonical, name, None)
        assert cls is not None, f"app.canonical has no {name} model yet"
        assert isinstance(cls, type) and issubclass(cls, BaseModel), (
            f"app.canonical.{name} should be a Pydantic model"
        )

        schema = spec[name]
        expected_props = set(schema["properties"])
        model_fields = {field.alias or key for key, field in cls.model_fields.items()}
        assert model_fields == expected_props, (
            f"app.canonical.{name} fields {sorted(model_fields)} differ from "
            f"canonical.yaml {sorted(expected_props)}"
        )

        expected_required = set(schema.get("required") or [])
        model_required = {key for key, field in cls.model_fields.items() if field.is_required()}
        assert model_required == expected_required, (
            f"app.canonical.{name} required fields {sorted(model_required)} differ from "
            f"canonical.yaml {sorted(expected_required)}"
        )


@pytest.mark.req("P-ADR-002")
def test_inline_enums_mirror_canonical_values():
    spec = _canonical()["$defs"]

    for enum_name, (model_name, property_name) in ENUM_FIELDS.items():
        cls = getattr(app.canonical, enum_name, None)
        assert cls is not None, f"app.canonical has no {enum_name} enum yet"
        assert isinstance(cls, type) and issubclass(cls, Enum), (
            f"app.canonical.{enum_name} should be an Enum"
        )
        assert issubclass(cls, str), f"app.canonical.{enum_name} should be a str Enum"

        expected = {str(value) for value in spec[model_name]["properties"][property_name]["enum"]}
        actual = {str(member.value) for member in cls}
        assert actual == expected, (
            f"app.canonical.{enum_name} values {sorted(actual)} differ from "
            f"canonical.yaml {property_name} values {sorted(expected)}"
        )
