"""Aggregate operator hints from the current verification and independent scoring."""

from collections import Counter

from .scoring import metric


def _action(row: dict, missing: list[str] | None, score: dict | None) -> str:
    """One first step per planned input. Never infer permission to publish."""
    issues = set(row["issues"])
    if issues & {"invalid_case", "unsafe_inputs"}:
        return "check_inputs"
    if issues & {"generation_failed", "missing_output"}:
        return "regenerate"
    if issues & {"snapshot_mismatch", "context_mismatch", "invalid_context"}:
        return "check_context"
    if issues & {"unsafe_input", "extraction_gap"}:
        return "check_source"
    if issues & {"unsafe_tool_path", "markdownlint_error", "mermaid_error"}:
        return "check_syntax"
    if row["decision"] == "REJECT":
        return "inspect_rejection"
    if row["decision"] not in {"COMPLETE", "PARTIAL"}:
        return "check_verification"
    if row["errors"]:
        return "check_claims"
    if row["score_failure"] not in (None, "no_reference"):
        return "check_scoring"
    if score and score["missing_analysis"]:
        return "check_extraction"
    if score and score["missing_generation"]:
        return "check_selection"
    if row["decision"] == "PARTIAL":
        if missing is not None and set(missing) <= {"build", "test"}:
            return "collect_ci_evidence"
        return "check_sections"
    return "continue_validation"


def diagnose(row: dict, report: dict | None, score: dict | None) -> dict:
    # Unchecked sections and the default False of an aborted check do not
    # establish missing evidence. Keep both unknown when verification stopped.
    missing = executed = None
    unresolved = Counter()
    if report:
        if row["decision"] in {"PARTIAL", "COMPLETE"}:
            missing = sorted(k for k, v in report["sections"].items() if v == "missing")
            executed = report["executed_tests"]
        for entry in report.get("diagnostics", []):
            if entry["impact"] == "unresolved":
                unresolved[entry["reason"]] += entry["count"]
    return {
        "next_action": _action(row, missing, score),
        "missing_sections": missing,
        "has_executed_tests": executed,
        "unresolved": dict(unresolved) if report is not None else None,
        "missing_analysis": len(score["missing_analysis"]) if score else None,
        "missing_generation": len(score["missing_generation"]) if score else None,
        "fact_errors": score["errors"] if score else None,
    }


def _combined(metrics: list[dict]) -> dict | None:
    if not metrics:
        return None
    return metric(
        sum(m["numerator"] for m in metrics), sum(m["denominator"] for m in metrics)
    )


def aggregate(rows: list[dict]) -> dict:
    details = [row["diagnostics"] for row in rows]
    scored = [d for d in details if d["fact_errors"] is not None]
    modules = [r["module_coverage"] for r in rows if r["module_coverage"] is not None]
    complete = [r for r in rows if r["decision"] == "COMPLETE"]
    checked = [r for r in complete if r["errors"] is not None]
    unresolved = Counter()
    for d in details:
        if d["unresolved"] is not None:
            unresolved.update(d["unresolved"])
    return {
        "next_actions": dict(Counter(d["next_action"] for d in details)),
        "missing_sections": dict(
            Counter(key for d in details for key in d["missing_sections"] or [])
        ),
        "unconfirmed_tests": sum(d["has_executed_tests"] is False for d in details),
        "unresolved": dict(unresolved),
        "score_failures": dict(
            Counter(r["score_failure"] for r in rows if r["score_failure"])
        ),
        "unknown_required": sum(r["required_features"] is None for r in rows),
        "missing_analysis": sum(d["missing_analysis"] for d in scored)
        if scored
        else None,
        "missing_generation": sum(d["missing_generation"] for d in scored)
        if scored
        else None,
        "fact_errors": _combined([d["fact_errors"] for d in scored]),
        "modules_checked": len(modules),
        "module_coverage": _combined(modules),
        "complete_with_errors": sum(r["errors"] > 0 for r in checked)
        if checked
        else None,
        "complete_unscored": len(complete) - len(checked),
    }
