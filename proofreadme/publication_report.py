"""Map live verification outcomes to policy v0. Never consume a saved verdict."""

from collections import Counter
from dataclasses import fields
from pathlib import Path
from typing import get_args

from .analysis.evidence import Execution, digest
from .analysis_report import AnalysisManifest
from .generation import render
from .generation.flow import components
from .managed import boundaries, sha
from .publication import Decision, Section, decide
from .report import InputError, load
from .verification import Result, output_digest, run_verification
from .verification.ai import ProposedAudit, pin, reconstruct
from .verification.binding import BoundAudit, load_context
from .verification.checks import Checks, selection

STATES = {"verified": "PASS", "missing": "MISSING", "contradiction": "FAIL"}


def matches_guidance(result: Result) -> bool:
    """A recomputed output digest is not proof that a clue is a run or a diagram."""
    store, audit, context = result.store, result.audit, result.context
    if audit.policy_version == "rules-1":
        return audit.guidance is None and audit.architecture_choice is None
    try:
        replacements = None
        if isinstance(audit, ProposedAudit):
            expected, replacements, _ = reconstruct(
                store, context, audit.plan, audit.proposal
            )
        else:
            expected = selection(store, None, omit_run=context.execution is None)
            if isinstance(audit, BoundAudit):
                expected = context.bind(expected)
        if audit != expected:
            return False
        canonical = render(store, expected, replacements=replacements)
        if context.managed is None:
            return result.files == canonical
        changes = result.report["changes"]
        if changes["files"] != {
            name: sha(text.encode()) for name, text in result.files.items()
        }:
            return False
        head, inside, _ = boundaries(result.files["README.md"])
        newline = "\r\n" if head.endswith("\r\n") else "\n"
        canonical["README.md"] = canonical["README.md"].replace("\n", newline)
        return {**result.files, "README.md": inside} == canonical
    except (KeyError, TypeError, ValueError, IndexError, AttributeError):
        return False


def consistent(result: Result) -> bool:
    """Bind the final checks to this live result, never to a caller-provided JSON."""
    report, store, audit = result.report, result.store, result.audit
    attempts = report.get("attempts")
    if not (
        store
        and audit
        and report.get("version") == ("2" if isinstance(audit, BoundAudit) else "1")
        and isinstance(attempts, list)
        and 1 <= len(attempts) <= 2
        and isinstance(attempts[-1], dict)
    ):
        return False
    run = result.context.execution
    executed = run is not None and any(
        f.module == run.module
        and f.object == run.run_id
        and isinstance(f.command, Execution)
        and (f.command.tests_run or 0) > 0
        for f in store.facts
    )
    return (
        attempts[-1] == {field.name: report.get(field.name) for field in fields(Checks)}
        and report.get("executed_tests") is executed
        and (run is not None or not (audit.sections.test or audit.sections.build))
        and store.repository == audit.repository == result.context.target.repository
        and store.snapshot == audit.snapshot == result.context.target.snapshot
        and report.get("context_digest") == digest(result.context.model_dump())
        and (
            not isinstance(audit, BoundAudit)
            or audit.context_digest == report["context_digest"]
        )
        and report.get("store_digest") == digest(store.model_dump())
        and (result.context.managed is not None)
        == isinstance(report.get("changes"), dict)
        and report.get("output_digest")
        == output_digest(result.files, audit, report.get("changes"))
        and matches_guidance(result)
    )


def policy_input(result: Result) -> dict:
    """Only explicitly verified, in-scope claims get PASS. Unknown checks block."""
    report, audit = result.report, result.audit
    states = report.get("sections", {})
    if not isinstance(states, dict):
        states = {}
    sections = {
        key: STATES.get(states[key], "FAIL")
        if isinstance(states.get(key), str)
        else "FAIL"
        for key in get_args(Section)
    }
    executed = report.get("executed_tests")
    expected_final = "incomplete" if "MISSING" in sections.values() else "verified"
    diagram = (
        "passed"
        if sections["architecture"] == "PASS"
        or (audit and result.store and components(result.store, audit))
        else "not_applicable"
    )
    safe = (
        report.get("safety_passed") is True
        and type(executed) is bool
        and set(states) == sections.keys()
        and report.get("issues") == []
        and report.get("final") == expected_final
        and report.get("syntax") == {"markdownlint": "passed", "mermaid": diagram}
        and audit is not None
        and audit.policy_version == report.get("policy_version")
        and (
            (
                (
                    audit.policy_version == "rules-3"
                    or (
                        isinstance(audit, ProposedAudit)
                        and audit.policy_version == "verified-ai-2"
                        and report.get("ai_digest") == pin(audit)
                    )
                )
                and audit.template_version == "ja-2"
                and audit.module_coverage is not None
                and audit.module_coverage.model_dump() == report.get("module_coverage")
            )
            or (
                audit.policy_version == "rules-1"
                and not isinstance(audit, BoundAudit)
                and audit.template_version == "ja-1"
                and "module_coverage" not in report
            )
        )
        and consistent(result)
        and all(
            sections[key] == ("PASS" if citations else "MISSING")
            for key, citations in audit.sections
        )
    )
    return {
        "sections": sections,
        "snapshotMatches": report.get("snapshot_matches") is True,
        "safetyPassed": safe,
        "hasExecutedTests": executed is True,
    }


def publication(result: Result) -> dict:
    data = policy_input(result)
    return {"input": data, "decision": decide(data)}


def evaluate_publication(dataset: Path) -> dict:
    """Use the benchmark inventory but never its expected claims or scores."""
    planned = {}
    for root in (dataset, dataset / "benchmark"):
        manifest = load(root / "analysis/manifest.json", AnalysisManifest)
        for case in manifest.cases:
            if case.case_id in planned:
                raise InputError("duplicate_case")
            planned[case.case_id] = root / case.dataset / case.case_id / "source"
    if len(planned) != 10:
        raise InputError("unexpected_case_count")
    rows = []
    for name, source in sorted(planned.items()):
        try:
            context = load_context(dataset / "verification" / f"{name}.json")
            if context.target.repository != name:
                raise InputError("wrong_context")
            result = run_verification(
                source, context, bind_context=False, baseline=True
            )
            # Preserve the Phase 5 comparison format without changing the
            # checks used by publication() or hiding new findings.
            comparison = result.report.copy()
            comparison["attempts"] = [a.copy() for a in result.report["attempts"]]
            for record in (comparison, *comparison["attempts"]):
                if not record["warnings"]:
                    record.pop("warnings")
            row = {**publication(result), "verification": comparison}
        except Exception as exc:  # noqa: BLE001 - keep the denominator, redact all raw inputs
            reason = (
                "invalid_context"
                if isinstance(exc, InputError)
                else "verification_error"
            )
            row = {
                "input": None,
                "decision": "REJECT",
                "verification": {"final": "blocked", "issues": [reason]},
            }
        rows.append({"case_id": name, **row})

    counts = Counter(r["decision"] for r in rows)
    return {
        "policy_version": "v0",
        "cases": rows,
        "totals": {
            "planned": len(planned),
            **{key: counts[key] for key in get_args(Decision)},
        },
    }
