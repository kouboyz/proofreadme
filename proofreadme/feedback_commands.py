"""Summarize standard guidance without copying commands or source identifiers."""

from collections import Counter

from .analysis.evidence import EvidenceStore, Execution, Fact
from .generation.commands import documented_example, local_instruction, omissions
from .generation.contract import Audit, command_exclusion

# Only fixed labels can become JSON keys, even if the generator adds new reasons.
_REASONS = {
    "unresolved_profile",
    "unresolved_pom",
    "extra_settings",
    "linked_project",
    "unknown_link",
    "unsupported_build",
    "unresolved_tests",
    "skipped",
    "unsafe",
}


def _execution(section: str, audit: Audit, run: Fact | None) -> str:
    if run is None:
        return "none"
    if audit.guidance.executions[0] in getattr(
        audit.sections, section
    ) and not command_exclusion(run, section):
        return "confirmed"
    record = run.command
    if record.exit_code and (
        run.usage == section or (section == "test" and record.tests_run is not None)
    ):
        return "failed"
    if section == "test" and record.tests_run == 0:
        return "zero_tests"
    return "unconfirmed"


def command_feedback(store: EvidenceStore, audit: Audit) -> dict:
    """Count guidance rows per section. A single run can support both sections."""
    info = audit.guidance
    result = {section: {"source": "unknown"} for section in ("build", "test")}
    if info is None:
        return result

    run = None
    if info.executions:
        ref = info.executions[0]
        run = next((f for f in store.facts if f.id == ref.fact_id), None)
        if (
            run is None
            or run.evidence_id != ref.evidence_id
            or not isinstance(run.command, Execution)
        ):
            return result

    for section in ("build", "test"):
        rows = [row for row in info.commands if row.section == section]
        source = rows[0].origin if rows else "none"
        if source not in ("pom", "definition", "execution", "none"):
            source = "unknown"
        targets = len({module for row in rows for module in row.targets})
        instructions = len(rows)
        reasons = Counter()
        # Both examples replace omission notices and show exactly one invocation.
        if documented_example(store, section, rows, info.executions):
            source = "documented_example"
            instructions = targets = 1
        elif local_instruction(store, section, rows, info.executions):
            source = "local_example"
            instructions = targets = 1
        elif run is None:
            for item in omissions(store, section, rows):
                reasons[item.reason if item.reason in _REASONS else "unknown"] += 1

        result[section] = {
            "source": source,
            "instructions": instructions,
            "target_modules": targets,
            "omissions": dict(sorted(reasons.items())),
            "execution": _execution(section, audit, run),
        }
    result["test"]["has_skips"] = bool(run and run.command.tests_skipped)
    return result
