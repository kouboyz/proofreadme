"""Publication policy v0. A COMPLETE result only permits further checks."""

import json
from typing import Literal, get_args

from pydantic import Field

from .models import Record, unique_keys

Decision = Literal["COMPLETE", "PARTIAL", "REJECT"]
Status = Literal["PASS", "MISSING", "FAIL"]
Section = Literal[
    "badges", "overview", "features", "tree", "architecture", "build", "test"
]


class _Input(Record):
    sections: dict[Section, Status] = Field(min_length=len(get_args(Section)))
    snapshotMatches: bool
    safetyPassed: bool
    hasExecutedTests: bool


def parse_input(raw: str | bytes) -> dict | None:
    """Reject invalid UTF-8, duplicate keys and schema violations without logging."""
    try:
        text = raw.decode("utf-8") if isinstance(raw, bytes) else raw
        data = json.loads(text, object_pairs_hook=unique_keys)
        return _Input.model_validate(data).model_dump()
    except (ValueError, RecursionError):
        return None


def decide(data: object) -> Decision:
    """Apply the rejection conditions before testing for missing evidence."""
    if not isinstance(data, dict):
        return "REJECT"
    try:
        checks = _Input.model_validate(data)
    except ValueError:
        return "REJECT"

    states = checks.sections.values()
    if not checks.snapshotMatches or not checks.safetyPassed or "FAIL" in states:
        return "REJECT"
    if "MISSING" in states or not checks.hasExecutedTests:
        return "PARTIAL"
    return "COMPLETE"
