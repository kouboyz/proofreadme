"""Share counts from this generation without copying provider or audit payloads."""

from collections import Counter
from typing import get_args

from .generation import Audit, Preview
from .generation.architecture_choice import Reason
from .generation.staged import Error
from .verification.ai import ProposedAudit

_STATUSES = {
    "skipped",
    "accepted",
    "partial",
    "rejected",
    "fallback",
    "reused",
    "timeout",
    "connection_error",
    "budget_exhausted",
}
_FALLBACK = {"input_budget", "retry_limit", "model_error", "protected_features"}
_REASONS = _FALLBACK | {
    *get_args(Error),
    *get_args(Reason),
    "unknown_field",
    "wrong_evidence",
    "unsupported_text",
    "duplicate",
    "incomplete_features",
    "empty_proposal",
    "stale_request",
    "wrong_selection",
}


def _code(value, allowed):
    return value if type(value) is str and value in allowed else "other"


def _count(value):
    return value if type(value) is int and value >= 0 else 0


def _reasons(values):
    return dict(Counter(_code(value, _REASONS) for value in values))


def _stage(data, replay):
    if replay or not isinstance(data, dict):
        return {
            "status": "replay" if replay else "skipped",
            "calls": 0,
            "accepted": None if replay else 0,
            "reasons": {},
            "retryable": False,
        }
    reasons = data.get("reasons")
    return {
        "status": _code(data.get("status"), _STATUSES),
        "calls": _count(data.get("calls")),
        "accepted": _count(data.get("accepted")),
        "reasons": _reasons(reasons) if isinstance(reasons, list) else {},
        "retryable": data.get("retryable") is True,
    }


def ai_feedback(audit: Audit | Preview, info: dict) -> dict:
    """Summarize live stages only. A replay makes no new model decisions."""
    mode = "disabled"
    if isinstance(audit, ProposedAudit):
        mode = "bound"
    elif isinstance(audit, Preview) and audit.method in ("direct", "replay"):
        mode = audit.method

    # Preview.ai and Preview.rejected are not a record of current calls.
    live = mode in ("direct", "bound") and isinstance(info.get("ai"), dict)
    ai = info["ai"] if live else {}
    stages = {
        name: _stage(ai.get(name), mode == "replay")
        for name in ("selection", "descriptions", "architecture")
    }
    if mode == "direct" and (
        stages["selection"]["status"] == "reused" or info.get("reuse_selection") is True
    ):
        mode = "reuse_selection"
    fallback = ai.get("fallback")
    rejected = info.get("rejected") if live else None
    return {
        "mode": mode,
        "calls": sum(stage["calls"] for stage in stages.values()),
        "fallback": None if fallback is None else _code(fallback, _FALLBACK),
        "rejected": _reasons(
            row.get("reason") if isinstance(row, dict) else None for row in rejected
        )
        if isinstance(rejected, list)
        else {},
        **stages,
    }
