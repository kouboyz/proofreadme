"""Bounded generation and verification. No policy decisions or target writes."""

from dataclasses import asdict, dataclass
from pathlib import Path

from ..analysis import extract
from ..analysis.evidence import EvidenceStore, digest
from ..analysis.scanner import scan
from ..generation import Audit, render
from ..generation.ai import Model, choose
from ..generation.selection import prepare
from ..generation.validation import check_inputs
from ..managed import ChangeError, boundaries, propose, with_examples
from .ai import ProposedAudit, pin
from .ai import reconstruct as reconstruct_proposal
from .binding import Context, matches, trace
from .bundle import read_bundle
from .checks import Checks, check_bundle, check_execution, selection
from .diagnostics import input_diagnostics
from .syntax import SyntaxTools

UNSAFE = {
    "symlink",
    "unsafe_file",
    "unsafe_name",
    "unsafe_value",
    "unsafe_ci",
    "changed_file",
}
CONFLICT = {"ci_goal_mismatch", "ci_module_mismatch", "unsupported_ci_location"}


@dataclass
class Result:
    report: dict
    files: dict[str, str]
    audit: Audit | None
    store: EvidenceStore | None
    context: Context


def output_digest(files: dict[str, str], audit: Audit, changes: dict | None) -> str:
    payload = [files, audit.model_dump()]
    if changes is not None:
        payload.append(changes)
    return digest(payload)


def run_verification(
    repo: Path,
    context: Context,
    *,
    bind_context: bool = True,
    baseline: bool = False,
    model: Model | None = None,
    from_dir: Path | None = None,
    ai_digest: str | None = None,
    parent_cache: Path | None = None,
    maven_profile: str | None = None,
    node: Path | None = None,
    tools_dir: Path | None = None,
) -> Result:
    """Reanalyse and regenerate once at most. A saved bundle is read-only."""
    if type(bind_context) is not bool or type(baseline) is not bool:
        raise ValueError("invalid binding mode")
    if baseline and bind_context:
        raise ValueError("legacy comparison requires unbound inputs")
    baseline = baseline or model is not None
    if model is not None and (bind_context or from_dir is not None):
        raise ValueError("cannot resample a saved or bound selection")
    tools = SyntaxTools(node, tools_dir, (repo, from_dir) if from_dir else (repo,))
    attempts = []
    failures = []
    fallback = False
    omit_run = False
    choice = None
    audit = None
    store = None
    files = {}
    final = "blocked"
    for index in range(2):
        changes = None
        handwritten_changes = None
        checks = Checks()
        try:
            snapshot = scan(
                repo, parent_cache=parent_cache, maven_profile=maven_profile
            )
            store = with_examples(
                repo, context.managed, extract(snapshot, context.target.repository)
            )
            checks.snapshot_matches = matches(context, snapshot, store)
            reasons = {i.reason for i in store.unresolved}
            if not checks.snapshot_matches:
                checks.fail("snapshot_mismatch")
            elif reasons & UNSAFE:
                checks.fail("unsafe_input")
            elif reasons & CONFLICT or not trace(snapshot, store):
                checks.fail("evidence_conflict")
            else:
                check_inputs(store)
                if from_dir is not None:
                    audit, files = read_bundle(from_dir, store)
                    omit_run = context.execution is None and any(
                        e.reason == "unverified_run" for e in audit.excluded
                    )
                else:
                    if model is not None and index == 0:
                        choice = choose(
                            store, prepare(store), "both", model, 11, failures
                        )
                        fallback = choice.policy_version == "rules-1"
                    audit = selection(store, choice, omit_run, baseline=baseline)
                    if bind_context:
                        audit = context.bind(audit)
                    files = render(store, audit)
                if isinstance(audit, ProposedAudit):
                    if audit.context_digest != digest(context.model_dump()):
                        checks.snapshot_matches = False
                        raise ChangeError("context_mismatch")
                    if not bind_context or ai_digest != pin(audit):
                        raise ChangeError("ai_digest_mismatch")
                elif ai_digest is not None:
                    raise ChangeError("unexpected_ai_digest")
                canonical = files
                if context.managed is not None:
                    if not bind_context:
                        raise ChangeError("managed_requires_binding")
                    # Derive the allowed bytes without trusting any supplied selection.
                    if isinstance(audit, ProposedAudit):
                        checked, replacements, _ = reconstruct_proposal(
                            store, context, audit.plan, audit.proposal
                        )
                        canonical = render(store, checked, replacements=replacements)
                    else:
                        canonical = render(store, selection(store, None, omit_run))
                    proposed, manifest = propose(repo, context.managed, canonical)
                    if from_dir is not None and files != proposed:
                        # Count affected READMEs, never managed text or badge edits.
                        try:
                            handwritten_changes = int(
                                boundaries(files.get("README.md", ""))[::2]
                                != boundaries(proposed["README.md"])[::2]
                            )
                        except ChangeError:
                            pass  # ambiguous boundaries cannot be measured
                        raise ChangeError("managed_change_scope")
                    handwritten_changes = manifest["handwritten_changes"]
                    files, changes = proposed, manifest
                check_bundle(
                    store,
                    audit,
                    canonical,
                    checks,
                    context=context if bind_context else None,
                    tools=tools,
                    baseline=baseline,
                    omit_run=omit_run,
                )
                if changes is not None and checks.warnings:
                    # The tools only see generated text. Report positions in
                    # the proposed file, including its handwritten prefix.
                    head, _, _ = boundaries(files["README.md"])
                    offset = head.count("\n")
                    checks.warnings = [
                        dict(w, line=w["line"] + offset) for w in checks.warnings
                    ]
                check_execution(
                    store,
                    checks,
                    attested=context.execution is not None,
                    omit_run=omit_run,
                )
                if reasons:
                    checks.issues.append("extraction_gap")
        except ChangeError as exc:
            checks.fail(str(exc))
        except (ValueError, OSError, RecursionError):
            checks.fail("invalid_input_or_bundle")
        attempts.append(asdict(checks))
        if not checks.issues:
            final = (
                "incomplete" if "missing" in checks.sections.values() else "verified"
            )
            break
        if from_dir is not None or set(checks.issues) - {
            "unattested_run",
            "extraction_gap",
        }:
            break
        omit_run = "unattested_run" in checks.issues

    accepted = final != "blocked"
    report = {
        "version": "2" if bind_context else "1",
        "context_digest": digest(context.model_dump()),
        "store_digest": digest(store.model_dump()) if accepted and store else None,
        "policy_version": audit.policy_version if accepted and audit else None,
        "output_digest": output_digest(files, audit, changes)
        if accepted and audit
        else None,
        "attempts": attempts,
        **attempts[-1],
        "final": final,
        "excluded": [e.model_dump() for e in audit.excluded]
        if accepted and audit
        else [],
        "ai": {
            "failures": failures,
            "retries": len(failures) - int(fallback),
            "fallback": fallback,
        },
    }
    if not baseline:
        report["module_coverage"] = (
            audit.module_coverage.model_dump()
            if accepted and audit and audit.module_coverage
            else None
        )
    if context.managed is not None:
        report["handwritten_changes"] = handwritten_changes
    if accepted and isinstance(audit, ProposedAudit):
        report["ai_digest"] = ai_digest
        report["ai"] = {
            "failures": [call.error for call in audit.plan.calls if call.error],
            "retries": audit.plan.retries,
            "fallback": audit.selection_fallback,
        }
        if audit.architecture_choice and audit.architecture_choice.fallback:
            report["ai"]["architecture_fallback"] = audit.architecture_choice.fallback
    if store and (store.unresolved or store.excluded_inputs):
        report["diagnostics"] = input_diagnostics(store)
    if accepted and changes is not None:
        report["changes"] = changes
    return Result(
        report,
        files if accepted else {},
        audit if accepted else None,
        store if accepted else None,
        context,
    )
