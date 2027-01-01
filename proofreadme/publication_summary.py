"""Recheck a trusted list of saved proposals. No stored decisions or publication."""

from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import get_args

from pydantic import Field

from .analysis.scanner import scan
from .analysis_report import Gold
from .generation_report import GenerationManifest, score_generation
from .models import Identifier, Record, Text
from .paths import check_parent_cache, overlaps
from .publication import Decision
from .publication_diagnostics import aggregate, diagnose
from .publication_report import publication
from .report import InputError, load
from .scoring import metric
from .verification import Result, run_verification
from .verification.binding import Digest, Name, load_context
from .verification.syntax import SyntaxTools


class Plan(Record):
    # Validate entries individually so one malformed row cannot drop its siblings.
    cases: dict[Name, object] = Field(min_length=1)


class Case(Record):
    repo: Text
    context: Text
    from_dir: Text | None
    parent_cache: Text | None = None
    maven_profile: Name | None = None
    ai_digest: Digest | None = None
    reference: object = None


class Reference(Record):
    dataset: Text
    case_id: Identifier


def _identity(path: Path) -> tuple[int, int] | None:
    try:
        info = path.stat()
        return info.st_dev, info.st_ino
    except (ValueError, OSError):
        return None


@dataclass
class Inputs:
    manifest: Path
    tools: SyntaxTools
    roots: set[tuple[int, int]]
    unsafe_tools: bool = False

    def untrusted(self, path: Path) -> bool:
        # Check aliases by identity, in path depth rather than plan size.
        return any(
            _identity(part) in self.roots
            for p in (path.absolute(), path.resolve())
            for part in (p, *p.parents)
        )


def _regular(path: Path) -> bool:
    return (
        not any(p.is_symlink() for p in (path, *path.absolute().parents))
        and path.is_file()
        and path.stat().st_nlink == 1
    )


def _output(repo: Path, bundle: Path) -> tuple[bool, str | None]:
    # A broken acquisition record or cache does not erase existing output.
    if overlaps(bundle, repo) or overlaps(repo, bundle):
        return False, "unsafe_inputs"
    if not bundle.exists():
        return False, "missing_output"
    return all(_regular(bundle / f) for f in ("README.md", "audit.json")), None


def _verify(row: dict, case: Case, inputs: Inputs) -> Result | None:
    if case.from_dir is None:
        row["issues"] = ["generation_failed"]
        return None
    base = inputs.manifest.parent
    repo, bundle = base / case.repo, base / case.from_dir
    context = base / case.context
    cache = base / case.parent_cache if case.parent_cache else None
    row["generated"], issue = _output(repo, bundle)
    if issue:
        row["issues"] = [issue]
        return None
    if (
        inputs.untrusted(inputs.manifest)
        or inputs.untrusted(context)
        or (cache is not None and inputs.untrusted(cache))
    ):
        row["issues"] = ["unsafe_inputs"]
        return None
    check_parent_cache(cache, repo, bundle, context, inputs.manifest)
    try:
        record = load_context(context)
    except InputError:
        row["issues"] = ["invalid_context"]
        return None
    if inputs.unsafe_tools:
        row["issues"] = ["unsafe_tool_path"]
        return None
    result = run_verification(
        repo,
        record,
        from_dir=bundle,
        parent_cache=cache,
        maven_profile=case.maven_profile,
        ai_digest=case.ai_digest,
        node=inputs.tools.node,
        tools_dir=inputs.tools.tools_dir,
    )
    decision = publication(result)["decision"]
    issues = sorted(set(result.report["issues"]))
    # Count the final document only. A retry is not a second README.
    if result.report["syntax"]["markdownlint"] in {"passed", "failed"}:
        row["warnings"] = dict(Counter(w["rule"] for w in result.report["warnings"]))
    row.update(
        decision=decision,
        issues=issues or (["policy_rejection"] if decision == "REJECT" else []),
        handwritten_changes=result.report.get("handwritten_changes"),
        module_coverage=result.report.get("module_coverage"),
    )
    return result


def _gold(raw: object, inputs: Inputs) -> tuple[Reference, Gold] | None:
    """The required groups are independent of a proposal's validity."""
    try:
        reference = Reference.model_validate(raw)
        path = (
            inputs.manifest.parent
            / reference.dataset
            / "analysis"
            / f"{reference.case_id}.json"
        )
        if inputs.untrusted(path) or not _regular(path):
            return None
        return reference, load(path, Gold)
    except (InputError, ValueError, OSError):
        return None


def _score(row: dict, case: Case, inputs: Inputs, result: Result | None) -> dict | None:
    base = inputs.manifest.parent
    if case.reference is None:
        row["score_failure"] = "no_reference"
        return
    row["score_failure"] = "invalid_reference"
    expected = _gold(case.reference, inputs)
    if expected is None:
        return
    reference, gold = expected
    row["required_features"] = len(gold.required_features)
    rules_path = base / reference.dataset / "generation/manifest.json"
    repo = base / case.repo
    if result is None or result.store is None or result.audit is None:
        row["score_failure"] = "unverified_output"
        return
    if inputs.untrusted(rules_path) or not _regular(rules_path):
        return
    allowed = load(rules_path, GenerationManifest).cases.get(reference.case_id)
    if allowed is None:
        return
    cache = base / case.parent_cache if case.parent_cache else None
    snapshot = scan(repo, parent_cache=cache, maven_profile=case.maven_profile)
    score = score_generation(gold, allowed, snapshot, result.store, result.audit)
    row.update(
        score_failure=None,
        errors=score["errors"]["numerator"],
        coverage=score["coverage"],
    )
    return score


def _case(name: str, raw: object, inputs: Inputs, diagnostics: bool) -> dict:
    row = {
        "case_id": name,
        "generated": False,
        "decision": None,
        "issues": [],
        "warnings": None,
        "handwritten_changes": None,
        "module_coverage": None,
        "required_features": None,
        "coverage": None,
        "errors": None,
        "score_failure": "invalid_case",
    }
    result = score = None
    try:
        case = Case.model_validate(raw)
    except ValueError:
        row["issues"] = ["invalid_case"]
        if isinstance(raw, dict):
            if expected := _gold(raw.get("reference"), inputs):
                _, gold = expected
                row["required_features"] = len(gold.required_features)
            paths = raw.get("repo"), raw.get("from_dir")
            if all(isinstance(p, str) and p.strip() for p in paths):
                try:
                    repo, bundle = (inputs.manifest.parent / p for p in paths)
                    row["generated"], _ = _output(repo, bundle)
                except (OSError, ValueError):
                    pass  # no independent evidence of output
    else:
        try:
            result = _verify(row, case, inputs)
        except Exception:  # noqa: BLE001 - keep the plan and never expose input or tool output
            row["issues"] = ["verification_error"]
        try:
            score = _score(row, case, inputs, result)
        except (InputError, ValueError, OSError):
            row["score_failure"] = "invalid_reference"
        except Exception:  # noqa: BLE001 - evaluation must not erase a live decision
            row["score_failure"] = "scoring_error"
    if diagnostics:
        row["diagnostics"] = diagnose(row, result.report if result else None, score)
    return row


def _totals(rows: list[dict]) -> dict:
    counts = Counter(r["decision"] for r in rows)
    warnings = Counter()
    for row in rows:
        if row["warnings"] is not None:
            warnings.update(row["warnings"])
    scored = [r for r in rows if r["coverage"] is not None]
    handwriting = [
        r["handwritten_changes"] for r in rows if r["handwritten_changes"] is not None
    ]
    known = [r["required_features"] for r in rows if r["required_features"] is not None]
    required = sum(known)
    covered = sum(r["coverage"]["numerator"] for r in scored)
    unscored = required - sum(r["coverage"]["denominator"] for r in scored)
    coverage = (
        metric(covered, required)
        if scored
        else {"numerator": None, "denominator": required, "rate": None}
    )
    return {
        "planned": len(rows),
        "generated": sum(r["generated"] for r in rows),
        **{key: counts[key] for key in get_args(Decision)},
        "not_evaluated": counts[None],
        "issues": dict(Counter(issue for r in rows for issue in r["issues"])),
        "warnings": dict(warnings),
        "markdown_checked": sum(r["warnings"] is not None for r in rows),
        "scored": len(scored),
        "unscored": len(rows) - len(scored),
        "errors": sum(r["errors"] for r in scored) if scored else None,
        "coverage": {**coverage, "unscored": unscored} if known else None,
        "handwritten_changes": sum(handwriting) if handwriting else None,
        "handwritten_checked": len(handwriting),
    }


def summarize_publication(
    manifest: Path,
    *,
    node: Path | None = None,
    tools_dir: Path | None = None,
    diagnostics: bool = False,
) -> dict:
    """Paths in the operator's manifest are relative to its parent directory."""
    if not _regular(manifest) or manifest.stat().st_size > 16 * 1024 * 1024:
        raise InputError("invalid_plan")
    plan = load(manifest, Plan)
    roots = {
        identity
        for raw in plan.cases.values()
        if isinstance(raw, dict)
        for key in ("repo", "from_dir")
        if isinstance(path := raw.get(key), str)
        and path.strip()
        and (identity := _identity(manifest.parent / path)) is not None
    }
    inputs = Inputs(manifest, SyntaxTools(node, tools_dir), roots)
    inputs.unsafe_tools = any(inputs.untrusted(path) for path in inputs.tools.paths())
    rows = [
        _case(name, raw, inputs, diagnostics)
        for name, raw in sorted(plan.cases.items())
    ]
    totals = _totals(rows)
    if diagnostics:
        totals["diagnostics"] = aggregate(rows)
    return {"policy_version": "v0", "cases": rows, "totals": totals}
