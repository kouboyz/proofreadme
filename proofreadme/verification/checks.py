"""Verify the generated bundle before passing canonical text to syntax tools."""

from dataclasses import dataclass, field

from ..analysis.evidence import EvidenceStore, Execution
from ..generation import render
from ..generation.ai import SelectionAudit, reconstruct
from ..generation.contract import FEATURE_LIMIT, Audit, Sections
from ..generation.guidance import collect
from ..generation.render import HEADINGS, sensitive_output
from ..generation.selection import exclude, fixed, prepare
from .ai import ProposedAudit
from .ai import reconstruct as reconstruct_proposal
from .binding import BoundAudit, Context
from .claims import read_claims
from .syntax import SyntaxTools, check_syntax


@dataclass
class Checks:
    sections: dict[str, str] = field(
        default_factory=lambda: dict.fromkeys(Sections.model_fields, "unchecked")
    )
    syntax: dict[str, str] = field(
        default_factory=lambda: dict.fromkeys(("markdownlint", "mermaid"), "unchecked")
    )
    warnings: list[dict] = field(default_factory=list)
    issues: list[str] = field(default_factory=list)
    safety_passed: bool = False
    snapshot_matches: bool = False
    executed_tests: bool = False

    def fail(self, reason: str, section: str | None = None) -> None:
        self.issues.append(reason)
        if section:
            self.sections[section] = "contradiction"


def selection(
    store: EvidenceStore,
    choice: Audit | None,
    omit_run: bool,
    *,
    baseline: bool = False,
    order: list[int] | None = None,
) -> Audit:
    pool = prepare(store)
    if omit_run:
        pool.build.clear()
        pool.test.clear()
        for f in store.facts:
            if isinstance(f.command, Execution):
                pool.excluded = [e for e in pool.excluded if e.fact_id != f.id]
                pool.excluded.append(exclude(f, "unverified_run"))
    if isinstance(choice, SelectionAudit):
        return reconstruct(store, pool, choice.mode, choice.selected)
    audit = fixed(store, pool, baseline=baseline, order=order)
    if not baseline:
        audit.guidance = collect(store, executed=not omit_run)
    return audit


def sections(markdown: str) -> dict[str, str]:
    blocks = markdown.split("\n## ")[1:]
    names = [part.partition("\n")[0] for part in blocks]
    if names != list(HEADINGS.values()):
        return {}
    return dict(zip(HEADINGS, blocks, strict=True))


def check_bundle(
    store: EvidenceStore,
    audit: Audit,
    files: dict[str, str],
    result: Checks,
    *,
    context: Context | None,
    omit_run: bool,
    tools: SyntaxTools,
    baseline: bool = False,
) -> None:
    replacements = None
    if isinstance(audit, ProposedAudit):
        if context is None or baseline:
            result.fail("missing_context_binding")
            return
        expected, replacements, _ = reconstruct_proposal(
            store, context, audit.plan, audit.proposal
        )
    else:
        expected = selection(store, audit, omit_run, baseline=baseline)
    if context is not None:
        if not isinstance(audit, BoundAudit):
            result.fail("missing_context_binding")
            return
        if not isinstance(expected, ProposedAudit):
            expected = context.bind(expected)
        if audit.context_digest != expected.context_digest:
            result.snapshot_matches = False
            result.fail("context_mismatch")
            return
    if audit != expected:
        result.fail("invalid_audit")
        return
    if isinstance(audit, SelectionAudit):
        size = len(prepare(store).candidates)
        if size <= FEATURE_LIMIT and len(audit.sections.features) != size:
            result.fail("incomplete_features")
            return
    canonical = (
        render(store, expected, replacements=replacements)
        if replacements is not None
        else render(store, expected)
    )
    if set(files) != set(canonical):
        result.fail("change_scope")
        return
    if sensitive_output(store, audit, files):
        result.fail("sensitive_output")
        return
    if any(
        text != canonical[name] for name, text in files.items() if name != "README.md"
    ):
        result.fail("invalid_badge", "badges")
        return
    markdown = files["README.md"]
    bodies = sections(markdown)
    if markdown != canonical["README.md"]:
        for key, body in sections(canonical["README.md"]).items():
            if bodies.get(key) != body:
                result.fail("claim_mismatch", key)
        if not result.issues:
            result.fail("invalid_document")
        return
    if not bodies or not markdown.startswith(f"# `{store.repository}`\n\n## "):
        result.fail("invalid_document")
        return
    for key in sorted(read_claims(bodies, store, audit, files)):
        result.fail("unsupported_claim", key)
    if result.issues:
        return
    for name, items in audit.sections:
        result.sections[name] = "verified" if items else "missing"
    diagram = None
    if audit.sections.architecture or "```mermaid" in bodies["architecture"]:
        diagram = (
            bodies["architecture"].partition("```mermaid\n")[2].partition("\n```")[0]
        )
        if not diagram:
            result.fail("missing_diagram", "architecture")
            return
    reasons = {}
    syntax = check_syntax(markdown, diagram, tools, reasons)
    result.syntax = dict(syntax)
    result.warnings = getattr(syntax, "warnings", [])
    if result.syntax.get("markdownlint") != "passed":
        result.fail("markdownlint_error")
    if result.syntax.get("mermaid") != ("passed" if diagram else "not_applicable"):
        result.fail("mermaid_error", "architecture")
    result.issues.extend(f"{key}_{reason}" for key, reason in reasons.items())
    result.safety_passed = not result.issues


def check_execution(
    store: EvidenceStore, result: Checks, *, attested: bool, omit_run: bool
) -> None:
    for f in store.facts:
        run = f.command
        if not isinstance(run, Execution):
            continue
        if not attested:
            if not omit_run:
                result.safety_passed = False
                result.issues.append("unattested_run")
                for key in ("build", "test"):
                    if result.sections[key] == "verified":
                        result.sections[key] = "unchecked"
            continue
        result.executed_tests = (run.tests_run or 0) > 0
        if run.exit_code != 0:
            if result.executed_tests or f.usage == "test":
                result.fail("failed_tests", "test")
            if f.usage == "build":
                result.fail("failed_build", "build")
