"""Result Envelope validation against the official JSON Schema.

Uses jsonschema with FormatChecker, plus an explicit strict RFC 3339
parse of completed_at — the format checker alone depends on optional
validator packages being installed, so the business code does not rely
on it exclusively.
"""
import json
from datetime import datetime
from pathlib import Path
import jsonschema

_SCHEMA = json.loads((Path(__file__).resolve().parent.parent / "schemas" / "result-envelope.schema.json").read_text())

def _strict_datetime(value):
    if not isinstance(value, str):
        raise jsonschema.ValidationError(f"{value!r} is not a valid date-time")
    v = value[:-1] + "+00:00" if value.endswith("Z") else value
    try:
        dt = datetime.fromisoformat(v)
    except ValueError:
        raise jsonschema.ValidationError(f"{value!r} is not a valid date-time")
    if dt.tzinfo is None:
        raise jsonschema.ValidationError(f"{value!r} is not a valid date-time (timezone required)")

def validate_result_envelope(data: dict):
    """Raises jsonschema.ValidationError on any violation (missing required
    field, bad enum, bad date-time format, extra properties)."""
    jsonschema.validate(data, _SCHEMA, format_checker=jsonschema.FormatChecker())
    _strict_datetime(data.get("completed_at"))
    return True
